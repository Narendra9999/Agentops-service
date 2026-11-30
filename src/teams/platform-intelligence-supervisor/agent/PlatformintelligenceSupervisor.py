"""Team-owned LangGraph supervisor. AgentOPS wraps this ordinary ResponsesAgent."""
import asyncio
import contextvars
import hashlib
import json
import queue
import threading
from pathlib import Path
import uuid

from workers import call_genie_as_user, call_platform

from mlflow.pyfunc import ResponsesAgent
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse, ResponsesAgentStreamEvent


class PlatformIntelligenceSupervisor(ResponsesAgent):
    def load_context(self, context):
        from databricks.sdk import WorkspaceClient
        from databricks_langchain import ChatDatabricks
        from langchain_core.tools import tool
        from langgraph.prebuilt import create_react_agent, ToolNode

        config = context.model_config or {}
        settings = config['supervisor']
        self.timeout = settings.get('timeout_seconds', 210)
        self.max_steps = settings.get('max_steps', 12)
        workers = settings['workers']
        endpoint = workers['platform_engineering']['endpoint_name']
        space_id = workers['cost_intelligence']['space_id']
        for label, value in [('endpoint_name', endpoint), ('space_id', space_id)]:
            if not isinstance(value, str) or not value.strip() or '/' in value:
                raise ValueError(f'{label} must be an existing resource name or ID')
        self.workspace = WorkspaceClient()
        manifest = json.loads((Path(__file__).resolve().parent.parent / 'configs/prompts.json').read_text())
        prompt = manifest['prompts']['supervisor']
        if hashlib.sha256(prompt['template'].encode()).hexdigest() != prompt['sha256']:
            raise ValueError('Supervisor prompt fingerprint mismatch')

        @tool
        async def platform_engineering(task: str) -> str:
            """Get concise Databricks evidence and citations; the supervisor writes the final answer."""
            return await call_platform(self.workspace, endpoint, task)

        @tool
        async def cost_intelligence(task: str) -> str:
            """Ask the existing Genie agent about costs, estimates, pricing, or missing workload inputs."""
            return await call_genie_as_user(space_id, task)

        model = ChatDatabricks(model=config['llm']['endpoint'], workspace_client=self.workspace,
                               temperature=0, max_retries=0, stream_usage=True,
                               max_tokens=config['llm'].get('max_tokens', 8192))
        if config['llm'].get('api') == 'ai_gateway':
            model.client.base_url = self.workspace.config.host.rstrip('/') + '/ai-gateway/mlflow/v1/'
        # Routing, tools and graph are owned by this team, not the AgentOPS wrapper.
        tools = ToolNode([platform_engineering, cost_intelligence], handle_tool_errors=False)
        router = create_react_agent(model, tools, prompt=prompt['template'])
        from langgraph.graph import StateGraph, MessagesState, START, END
        from langchain_core.messages import SystemMessage, HumanMessage

        async def final_answer(state):
            # No tools are bound here: only this node's text is public streaming output.
            answer = await model.ainvoke([SystemMessage(content=(
                "Produce the final user-facing answer using the conversation and worker evidence. "
                "Preserve citations and uncertainty. Do not invent facts or describe internal routing."
            )), *state['messages'], HumanMessage(content=(
                'Now provide the final answer to the original user request using the evidence above. '
                'Preserve source citations and distinguish assumptions from confirmed facts.'
            ))])
            return {'messages': [answer]}

        graph = StateGraph(MessagesState)
        graph.add_node('routing', router)
        graph.add_node('final_answer', final_answer)
        graph.add_edge(START, 'routing')
        graph.add_edge('routing', 'final_answer')
        graph.add_edge('final_answer', END)
        self.graph = graph.compile()

    @staticmethod
    def _messages(request):
        messages = []
        for item in request.input:
            data = item.model_dump(exclude_none=True) if hasattr(item, 'model_dump') else item
            if data.get('role') not in {'user', 'assistant'}:
                raise ValueError('Only user and assistant conversation messages are accepted')
            content = data.get('content', '')
            if isinstance(content, list):
                content = '\n'.join(p.get('text', '') for p in content
                                    if p.get('type') in {'input_text', 'output_text', 'text'})
            messages.append({'role': data['role'], 'content': content})
        if not messages or messages[-1]['role'] != 'user':
            raise ValueError('A final user message is required')
        return messages

    async def _run(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:
        messages = self._messages(request)
        async with asyncio.timeout(self.timeout):
            result = await self.graph.ainvoke({'messages': messages},
                                             config={'recursion_limit': self.max_steps})
        final = result['messages'][-1]
        if final.type != 'ai' or getattr(final, 'tool_calls', None):
            raise RuntimeError('Supervisor did not finish with an assistant answer')
        content = final.content
        if isinstance(content, list):
            content = '\n'.join(p.get('text', '') for p in content if isinstance(p, dict))
        if not str(content).strip():
            raise RuntimeError('Supervisor returned no answer')
        return ResponsesAgentResponse(output=[self.create_text_output_item(
            text=str(content), id=str(uuid.uuid4()))])

    def predict(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:
        return asyncio.run(self._run(request))

    async def _stream(self, request):
        messages = self._messages(request)
        item_id = str(uuid.uuid4())
        text = ''
        async with asyncio.timeout(self.timeout):
            async for event in self.graph.astream_events(
                {'messages': messages}, config={'recursion_limit': self.max_steps}, version='v2'
            ):
                if event.get('event') != 'on_chat_model_stream':
                    continue
                if event.get('metadata', {}).get('langgraph_node') != 'final_answer':
                    continue
                chunk = event['data']['chunk']
                if getattr(chunk, 'tool_calls', None) or getattr(chunk, 'tool_call_chunks', None):
                    raise RuntimeError('Final-answer stage unexpectedly requested a tool')
                content = chunk.content
                if isinstance(content, list):
                    content = ''.join(p.get('text', '') for p in content
                        if isinstance(p, dict) and p.get('type') in {'text', 'output_text'})
                if not isinstance(content, str):
                    raise RuntimeError('Unsupported final-answer stream content')
                if content:
                    text += content
                    yield ResponsesAgentStreamEvent(type='response.output_text.delta',
                        item_id=item_id, delta=content)
        if not text.strip():
            raise RuntimeError('Supervisor returned no streamed answer')
        yield ResponsesAgentStreamEvent(type='response.output_item.done',
            item=self.create_text_output_item(text=text, id=item_id))

    def predict_stream(self, request: ResponsesAgentRequest):
        # MLflow consumes a synchronous iterator; the graph's async tools stay on
        # one producer task and event loop for the lifetime of the request.
        results = queue.Queue(maxsize=1)
        stopped = threading.Event()
        owner = {}

        async def produce():
            owner.update(loop=asyncio.get_running_loop(), task=asyncio.current_task())
            stream = self._stream(request)
            try:
                async for event in stream:
                    while not stopped.is_set():
                        try:
                            results.put_nowait(event)
                            break
                        except queue.Full:
                            await asyncio.sleep(0.01)
                    if stopped.is_set():
                        return
            finally:
                await stream.aclose()

        def run():
            try:
                asyncio.run(produce())
            except BaseException as exc:
                if not stopped.is_set():
                    while not stopped.is_set():
                        try:
                            results.put(exc, timeout=0.05)
                            break
                        except queue.Full:
                            continue
            finally:
                owner['finished'] = True

        context = contextvars.copy_context()
        thread = threading.Thread(target=context.run, args=(run,), daemon=True)
        thread.start()
        try:
            while not owner.get('finished') or not results.empty():
                try:
                    value = results.get(timeout=0.1)
                except queue.Empty:
                    continue
                if isinstance(value, BaseException):
                    raise value
                yield value
        finally:
            stopped.set()
            if not owner.get('finished') and 'loop' in owner:
                try:
                    owner['loop'].call_soon_threadsafe(owner['task'].cancel)
                except RuntimeError:
                    pass
            thread.join(timeout=2)
