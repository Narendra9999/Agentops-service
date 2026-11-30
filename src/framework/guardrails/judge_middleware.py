"""Ranked, prompt-configured LLM guardrails with invocation-local stream state."""
import asyncio
from contextlib import aclosing
from dataclasses import dataclass
import math

import mlflow
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse

from .judge import DatabricksJudge, JudgeDecision, BUILTIN_PROMPTS
from .pii import SensitiveDataDetector, SensitiveDataEvaluator, CLASSIFICATIONS


@dataclass(frozen=True)
class Policy:
    name: str
    type: str
    rank: int
    phases: tuple[str, ...]
    conversation_window: int
    model: str
    prompt: str
    response_evaluation: str
    action: str
    timeout_seconds: float
    max_tokens: int
    engine: str
    classifications: tuple[str, ...]

    @classmethod
    def load(cls, raw):
        allowed = set(cls.__dataclass_fields__) | {'enabled'}
        if not isinstance(raw, dict) or set(raw) - allowed:
            raise ValueError('Unknown guardrail policy fields')
        data = {'rank': 0, 'phases': ['input', 'output'], 'conversation_window': 1,
                'response_evaluation': 'full', 'action': 'block', 'timeout_seconds': 30,
                'max_tokens': 1024, **raw}
        data.pop('enabled', None)
        data.setdefault('type', 'custom')
        if data['type'] == 'pii':
            data['action'] = raw.get('action', 'mask')
            # Preserve existing policy files while exposing mask as the canonical action.
            if data['action'] == 'redact':
                data['action'] = 'mask'
        data.setdefault('engine', 'deterministic' if data['type'] == 'pii' else 'llm')
        if data['engine'] not in ('llm', 'deterministic'):
            raise ValueError('Guardrail engine must be llm or deterministic')
        if (data['type'] == 'pii') != (data['engine'] == 'deterministic'):
            raise ValueError('PII uses deterministic evaluation; other types use llm')
        if data['type'] in BUILTIN_PROMPTS:
            data.setdefault('prompt', BUILTIN_PROMPTS[data['type']])
        if data['engine'] == 'deterministic':
            if data.get('model') or data.get('prompt'):
                raise ValueError('Deterministic PII does not use a judge model or prompt')
            data.update(model='', prompt='')
            classifications = data.get('classifications', list(CLASSIFICATIONS))
            SensitiveDataDetector(classifications)
            data['classifications'] = tuple(dict.fromkeys(classifications))
        else:
            if 'classifications' in data:
                raise ValueError('classifications applies only to deterministic PII')
            data['classifications'] = ()
        fields = ('name', 'type', 'model', 'prompt') if data['engine'] == 'llm' else ('name', 'type')
        for field in fields:
            if not isinstance(data.get(field), str) or not data[field].strip():
                raise ValueError(f'Guardrail {field} must be a nonempty string')
        phases = data['phases']
        if not isinstance(phases, list) or not phases or any(p not in ('input', 'output') for p in phases):
            raise ValueError('Guardrail phases must select input and/or output')
        if len(set(phases)) != len(phases):
            raise ValueError('Duplicate guardrail phase')
        for field in ('rank', 'conversation_window', 'max_tokens'):
            if type(data[field]) is not int or (field != 'rank' and data[field] < 1):
                raise ValueError(f'Invalid guardrail {field}')
        timeout = data['timeout_seconds']
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('Guardrail timeout_seconds must be finite and positive')
        if data['response_evaluation'] not in ('streaming', 'full'):
            raise ValueError('response_evaluation must be streaming or full')
        actions = ('mask', 'block') if data['type'] == 'pii' else ('block', 'redact')
        if data['action'] not in actions:
            raise ValueError(f'Guardrail action must be one of {actions}')
        data['phases'] = tuple(phases)
        return cls(**data)


class GuardrailBlocked(Exception):
    def __init__(self, decision, approved_item=None):
        self.decision = decision
        self.approved_item = approved_item
        super().__init__('Guardrail blocked output')


def _text_slots(value, path=()):
    """Only selected user-visible content enters this traversal, never IDs/usage."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, list):
        for key, child in enumerate(value):
            yield from _text_slots(child, path + (key,))
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _text_slots(child, path + (key,))


def _message_slots(message, prefix):
    content = message.get('content')
    if isinstance(content, str):
        yield prefix + ('content',), content
    elif isinstance(content, list):
        for i, part in enumerate(content):
            if isinstance(part, dict) and part.get('type') in ('text', 'input_text', 'output_text') and isinstance(part.get('text'), str):
                yield prefix + ('content', i, 'text'), part['text']


def _replace(payload, slots, values):
    for (path, _), replacement in zip(slots, values):
        current = payload
        for key in path[:-1]:
            current = current[key]
        current[path[-1]] = replacement


class JudgeGuardrailMiddleware:
    def __init__(self, config, *, judge=None):
        if set(config) - {'enabled', 'policies', 'stream_chunk_chars', 'max_evaluation_chars'}:
            raise ValueError('Unknown guardrail configuration; use input/output phases in policies')
        if type(config.get('enabled', True)) is not bool:
            raise ValueError('guardrails.enabled must be boolean')
        self.enabled = config.get('enabled', True)
        raw = config.get('policies', [])
        if not isinstance(raw, list):
            raise ValueError('guardrails.policies must be a list')
        policies = []
        for entry in raw:
            if not isinstance(entry, dict) or type(entry.get('enabled', True)) is not bool:
                raise ValueError('Guardrail policies must be objects with boolean enabled')
            if entry.get('enabled', True):
                policies.append(Policy.load(entry))
        if len({p.name for p in policies}) != len(policies):
            raise ValueError('Guardrail names must be unique')
        self.policies = tuple(sorted(policies, key=lambda p: p.rank))
        self.judge = judge or DatabricksJudge()
        self.stream_chunk_chars = config.get('stream_chunk_chars', 256)
        self.max_evaluation_chars = config.get('max_evaluation_chars', 64000)
        if any(type(v) is not int or v <= 0 for v in (self.stream_chunk_chars, self.max_evaluation_chars)):
            raise ValueError('Guardrail character limits must be positive integers')

    def _policies(self, phase):
        items = self.policies if phase == 'input' else reversed(self.policies)
        return tuple(p for p in items if phase in p.phases) if self.enabled else ()

    @property
    def has_output(self):
        return bool(self._policies('output'))

    @property
    def incremental_output(self):
        policies = self._policies('output')
        return bool(policies) and all(p.response_evaluation == 'streaming' and (
            (p.action == 'block' and p.engine == 'llm') or
            (p.action == 'mask' and p.engine == 'deterministic')) for p in policies)

    @property
    def buffers_output(self):
        # Redaction can rewrite prior text; it always needs whole-response buffering.
        return self.has_output and not self.incremental_output

    @staticmethod
    def _record(phase, decision):
        tags = {f'agentops.guardrail.{phase}.blocked': str(decision['blocked']).lower()}
        if decision.get('blocked_by'):
            tags[f'agentops.guardrail.{phase}.blocked_by'] = decision['blocked_by']
        mlflow.update_current_trace(tags=tags)

    async def _evaluate(self, policy, texts, phase, context):
        with mlflow.start_span(name=f'guardrail:{policy.name}', span_type='GUARDRAIL') as span:
            span.set_attributes({'agentops.guardrail.phase': phase, 'agentops.guardrail.rank': policy.rank,
                'agentops.guardrail.type': policy.type, 'agentops.guardrail.model': policy.model,
                'agentops.guardrail.engine': policy.engine,
                'agentops.guardrail.evaluation_chars': sum(map(len, texts))})
            try:
                if sum(map(len, texts)) > self.max_evaluation_chars:
                    raise ValueError('Guardrail evaluation size exceeded')
                async with asyncio.timeout(policy.timeout_seconds):
                    evaluator = SensitiveDataEvaluator() if policy.engine == 'deterministic' else self.judge
                    decision = await evaluator.evaluate(policy, texts, phase=phase, context=context)
                # Injected judges must honor the same strict contract as the transport.
                if not isinstance(decision, JudgeDecision) or type(decision.flagged) is not bool or not isinstance(decision.reason, str):
                    raise ValueError('Invalid judge decision')
                if decision.replacement is not None and not all(isinstance(x, str) for x in decision.replacement):
                    raise ValueError('Invalid judge replacement')
                span.set_attribute('agentops.guardrail.flagged', decision.flagged)
                if decision.classifications:
                    span.set_attribute('agentops.guardrail.classifications', list(decision.classifications))
                    mlflow.update_current_trace(tags={f'agentops.guardrail.{phase}.{policy.name}.classifications':
                                                     ','.join(decision.classifications)})
                return decision, False
            except asyncio.CancelledError:
                raise
            except Exception:
                span.set_attribute('agentops.guardrail.error', True)
                return JudgeDecision(True, 'Guardrail evaluation unavailable'), True

    async def _check(self, policy, slots, payload, phase, context):
        texts = [text for _, text in slots]
        decision, error = await self._evaluate(policy, texts, phase, context)
        record = None
        if context is not None:
            from .pii import SensitiveDataDetector
            detector = SensitiveDataDetector()
            record = {'name': policy.name, 'type': policy.type, 'phase': phase,
                      'action': policy.action, 'flagged': None if error else decision.flagged,
                      'status': 'error' if error else 'evaluated', 'blocked': bool(error or decision.flagged),
                      'evaluation_count': 1}
            if not error and decision.confidence is not None:
                record['confidence'] = decision.confidence
            if decision.flagged or error:
                record['reason'] = detector.redact(decision.reason, detector.detect(decision.reason))[:500]
            if decision.classifications:
                record['classifications'] = list(decision.classifications)
            records = context.setdefault('guardrail_evaluations', [])
            previous = next((r for r in records if r['name'] == policy.name and r['phase'] == phase), None)
            if previous is not None:
                record['evaluation_count'] += previous['evaluation_count']
                records.remove(previous)
            records.append(record)
        if not decision.flagged:
            return None
        if policy.action in ('redact', 'mask') and not error and decision.replacement is not None:
            if len(decision.replacement) == len(slots):
                clean, failed = await self._evaluate(policy, list(decision.replacement), phase, context)
                if not failed and not clean.flagged:
                    if record is not None:
                        record.update(blocked=False, redacted=True)
                        if policy.action == 'mask':
                            record['masked'] = True
                    _replace(payload, slots, decision.replacement)
                    mlflow.update_current_trace(tags={f'agentops.guardrail.{phase}.redacted': 'true'})
                    return None
        return {'blocked': True, 'blocked_by': policy.name, 'error': error, 'classifications': list(decision.classifications),
                'message': 'Content could not be verified. Please try again.' if error else 'Content filtered by guardrails.'}

    async def process_request(self, request, *, context=None):
        payload = request.model_dump(exclude_none=True)
        for policy in self._policies('input'):
            # A turn starts at a user message and includes subsequent replies/tools.
            starts = [i for i, m in enumerate(payload['input']) if m.get('role') == 'user']
            start = starts[-policy.conversation_window] if len(starts) >= policy.conversation_window else 0
            slots = [slot for i, message in enumerate(payload['input']) if i >= start
                     for slot in _message_slots(message, ('input', i))]
            before = [text for _, text in slots]
            decision = await self._check(policy, slots, payload, 'input', context)
            if [text for _, text in self._request_slots(payload, start)] != before and (request.custom_inputs or {}).get('application_context') is not None:
                raise ValueError('Input redaction requires verification and rebinding of signed application context')
            if decision:
                self._record('input', decision)
                return request, decision
        result = {'blocked': False}
        if self._policies('input'):
            self._record('input', result)
        return ResponsesAgentRequest.model_validate(payload), result

    @staticmethod
    def _request_slots(payload, start):
        return [slot for i, message in enumerate(payload['input']) if i >= start
                for slot in _message_slots(message, ('input', i))]

    async def process_response(self, response, *, user_message='', context=None, stream_judge_text=None):
        payload = response.model_dump(exclude_none=True)
        for policy in self._policies('output'):
            slots = [slot for i, item in enumerate(payload['output'])
                     for slot in _message_slots(item, ('output', i))]
            artifact = (payload.get('custom_outputs') or {}).get('genie_result')
            if isinstance(artifact, dict):
                for field in ('tables', 'charts', 'text', 'summary'):
                    if field in artifact:
                        slots.extend(_text_slots(artifact[field], ('custom_outputs', 'genie_result', field)))
            if stream_judge_text is not None and policy.engine == 'llm':
                # Incremental LLM policies block only; the full payload remains
                # available to deterministic PII masking and final rendering.
                slots = [((), stream_judge_text)]
            decision = await self._check(policy, slots, payload, 'output', context)
            if decision:
                self._record('output', decision)
                return response, decision
        decision = {'blocked': False}
        if self.has_output:
            self._record('output', decision)
        return ResponsesAgentResponse.model_validate(payload), decision

    async def process_stream(self, upstream, *, context=None):
        """Supported stream: one assistant text item with deltas and completion.

        Judge the previous and current blocks before releasing pending deltas. Unknown public
        content fails closed; full mode supports buffered structured responses.
        """
        from mlflow.types.responses import ResponsesAgentStreamEvent
        accumulated = ''
        pending = []
        checked_length = 0
        previous_block = ''
        item_id = None
        completed = False
        released = ''
        masking = any(p.action == 'mask' for p in self._policies('output'))

        def denial(decision):
            decision.setdefault('blocked_by', 'stream_contract')
            self._record('output', decision)
            approved_item = ({'id': item_id, 'type': 'message', 'role': 'assistant',
                'content': [{'type': 'output_text', 'text': released}]}
                if released else None)
            return GuardrailBlocked(decision, approved_item)

        async with aclosing(upstream) as events:
            async for event in events:
                data = event.model_dump(exclude_none=True)
                if event.type == 'response.output_text.delta':
                    if completed or (item_id is not None and data.get('item_id') != item_id):
                        raise denial({'blocked': True, 'message': 'Use full evaluation for multi-item streams.'})
                    item_id = data.get('item_id')
                    accumulated += data.get('delta', '')
                    pending.append(event)
                    if len(accumulated) - checked_length < self.stream_chunk_chars:
                        continue
                elif event.type == 'response.output_item.done':
                    item = data.get('item') or {}
                    content = item.get('content') or []
                    if completed or item.get('type') != 'message' or item.get('role') != 'assistant' or len(content) != 1 or content[0].get('type') != 'output_text':
                        raise denial({'blocked': True, 'message': 'Use full evaluation for structured streams.'})
                    if content[0].get('annotations'):
                        raise denial({'blocked': True, 'message': 'Use full evaluation for annotated streams.'})
                    final_text = content[0].get('text', '')
                    if item_id is not None and (item.get('id') != item_id or final_text != accumulated):
                        raise denial({'blocked': True, 'message': 'Stream content did not match its final answer.'})
                    accumulated = final_text
                    item_id = item.get('id')
                    completed = True
                    pending.append(event)
                elif event.type in ('response.in_progress',):
                    # Activity may contain unreviewed content. Do not forward it.
                    continue
                elif event.type in ('error', 'response.failed', 'response.incomplete'):
                    raise RuntimeError('Target stream failed')
                elif event.type in ('response.created', 'response.completed', 'response.in_progress'):
                    continue
                else:
                    raise denial({'blocked': True, 'message': 'Use full evaluation for this stream format.'})
                candidate = ResponsesAgentResponse(output=[{'type': 'message', 'role': 'assistant',
                    'id': item_id or 'guardrail-stream', 'content': [{'type': 'output_text', 'text': accumulated}]}],
                    custom_outputs=data.get('custom_outputs') if completed else None)
                current_block = accumulated[checked_length:]
                judge_window = previous_block + current_block
                checked, decision = await self.process_response(
                    candidate, context=context, stream_judge_text=judge_window)
                if decision['blocked']:
                    raise denial(decision)
                if current_block:
                    previous_block = current_block
                if masking:
                    # Retain more than the longest supported identifier (254-char email).
                    # Detect on the full raw prefix so labels and split identifiers retain context.
                    cutoff = len(accumulated) if completed else max(0, len(accumulated) - 512)
                    if not completed:
                        while cutoff and not accumulated[cutoff - 1].isspace():
                            cutoff -= 1
                    selected = sorted({tag for policy in self._policies('output')
                        if policy.action == 'mask' for tag in policy.classifications})
                    detector = SensitiveDataDetector(selected)
                    findings = detector.detect(accumulated)
                    # Walk backwards so moving the boundary also checks earlier overlapping spans.
                    for finding in reversed(findings):
                        if finding.start < cutoff < finding.end:
                            cutoff = finding.start
                    safe = detector.redact(accumulated[:cutoff],
                        [f for f in findings if f.end <= cutoff])
                    if completed:
                        safe = checked.output[0].content[0]['text']
                    if not safe.startswith(released):
                        raise denial({'blocked': True, 'message': 'Stream masking could not preserve approved text.'})
                    if safe[len(released):]:
                        yield ResponsesAgentStreamEvent(type='response.output_text.delta',
                            item_id=item_id, delta=safe[len(released):])
                    released = safe
                    pending.clear()
                    checked_length = len(accumulated)
                    if completed:
                        item = checked.output[0].model_dump(exclude_none=True)
                        metadata = dict(checked.custom_outputs or {})
                        if context is not None:
                            metadata['guardrails'] = {'evaluations': [dict(r) for r in context.get('guardrail_evaluations', [])]}
                        yield ResponsesAgentStreamEvent(type='response.output_item.done', item=item,
                            custom_outputs=metadata)
                    continue
                # Only text deltas and checked completion are public.
                for approved in pending:
                    if approved.type == 'response.output_text.delta':
                        released += approved.delta
                        # Never attach unreviewed target metadata to a released delta.
                        yield ResponsesAgentStreamEvent(type=approved.type, item_id=item_id, delta=approved.delta)
                    else:
                        if context is not None:
                            metadata = dict(approved.custom_outputs or {})
                            metadata['guardrails'] = {'evaluations': [dict(r) for r in context.get('guardrail_evaluations', [])]}
                            approved = approved.model_copy(update={'custom_outputs': metadata})
                        yield approved
                pending.clear()
                checked_length = len(accumulated)
            if not completed:
                raise RuntimeError('Guarded stream ended without a completed text item')
