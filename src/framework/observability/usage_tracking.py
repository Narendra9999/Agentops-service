"""Request usage capture and trace metrics shared by agent runtimes.

Capture adapters choose one source per invocation; all sources use the same
normalization and accounting path. Model invocation errors are never retried here.
"""
import logging
import threading

import mlflow
import time
from typing import Optional

from framework.observability.token_usage import (
    as_dict, normalize_usage, response_usage, export_native_model_usage,
)

try:
    from langchain_core.callbacks import get_usage_metadata_callback
except Exception:
    get_usage_metadata_callback = None

try:
    from langchain_core.callbacks.base import BaseCallbackHandler
except Exception:
    BaseCallbackHandler = object

try:
    from tools.token_tracker import TokenTracker
except Exception:
    try:
        from token_tracker import TokenTracker
    except Exception:
        TokenTracker = None


logger = logging.getLogger(__name__)

def emit_standard_trace_metrics(
    start_time: float,
    request_context: Optional[dict] = None,
    status: str = "success",
    extra_tags: Optional[dict] = None,
) -> dict:
    """Emit the standard AgentOPS trace metrics in one MLflow update call.

    This is the shared entry point for team agents that are not direct subclasses
    of AgentOPSBase. It centralizes latency, status, and token-cost tags so team
    notebooks only need to populate request_context["token_usage"].
    """
    trace_tags = {
        "agentops.latency_ms": str(round((time.time() - start_time) * 1000, 2)),
        "agentops.status": status,
    }

    if request_context:
        thread_id = request_context.get("thread_id", "")
        user_id = request_context.get("user_id", "")
        if thread_id:
            trace_tags["agentops.thread_id"] = str(thread_id)
        if user_id:
            trace_tags["agentops.user_id"] = str(user_id)

        token_history = request_context.get("token_usage_history")
        token_usage = request_context.get("token_usage")

        if token_history:
            if not isinstance(token_history, (list, tuple)):
                token_history = [token_history]

            total_prompt = total_completion = total_reasoning = total_cached = total_tokens = 0
            total_cost = 0.0
            llm_requests = 0
            by_category = {}
            for usage in token_history:
                if hasattr(usage, "to_dict"):
                    usage = usage.to_dict()
                if isinstance(usage, dict):
                    category = usage.get("usage_category", "agent")
                    bucket = by_category.setdefault(category, {"prompt": 0, "completion": 0, "total": 0, "requests": 0, "cost": 0.0})
                    for target, source in (("prompt", "prompt_tokens"), ("completion", "completion_tokens"), ("total", "total_tokens"), ("requests", "requests")):
                        bucket[target] += int(usage.get(source, 1 if source == "requests" else 0) or 0)
                    bucket["cost"] += float(usage.get("total_cost_usd", usage.get("cost_usd", 0.0)) or 0.0)
                    total_prompt += int(usage.get("prompt_tokens", 0) or 0)
                    total_completion += int(usage.get("completion_tokens", 0) or 0)
                    total_reasoning += int(usage.get("reasoning_tokens", usage.get("thinking_tokens", 0)) or 0)
                    total_cached += int(usage.get("cached_tokens", 0) or 0)
                    total_tokens += int(usage.get("total_tokens", 0) or 0)
                    total_cost += float(usage.get("total_cost_usd", usage.get("cost_usd", 0.0)) or 0.0)
                    llm_requests += int(usage.get("requests", 1) or 1)

            trace_tags.update({
                "agentops.tokens.prompt": str(total_prompt),
                "agentops.tokens.completion": str(total_completion),
                "agentops.tokens.total": str(total_tokens),
                "agentops.cost_usd": f"{total_cost:.6f}",
                "agentops.llm_requests": str(llm_requests),
            })
            for category, counts in by_category.items():
                for field in ("prompt", "completion", "total"):
                    trace_tags[f"agentops.tokens.{category}.{field}"] = str(counts[field])
                trace_tags[f"agentops.llm_requests.{category}"] = str(counts["requests"])
                trace_tags[f"agentops.cost.{category}_usd"] = f'{counts["cost"]:.6f}'
            if total_reasoning > 0:
                trace_tags["agentops.tokens.reasoning"] = str(total_reasoning)
            if total_cached > 0:
                trace_tags["agentops.tokens.cached"] = str(total_cached)
        elif token_usage and hasattr(token_usage, "to_tags"):
            trace_tags.update(token_usage.to_tags())

    if request_context:
        trace_tags.update(request_context.get("usage_tags", {}))
    if extra_tags:
        trace_tags.update(extra_tags)

    try:
        mlflow.update_current_trace(tags=trace_tags)
    except Exception as exc:
        logger.warning("Could not attach standard trace metrics: %s", exc)

    return trace_tags



def record_usage(usages, request_context, model_name="", *, category="agent"):
    """Normalize and record one batch of model-call usage exactly once."""
    if request_context is None:
        return False
    records = []
    for usage in usages:
        normalized = normalize_usage(usage)
        if normalized and normalized["total_tokens"] > 0:
            records.append({"prompt_tokens": normalized["input_tokens"],
                            "completion_tokens": normalized["output_tokens"],
                            "total_tokens": normalized["total_tokens"],
                            "cached_tokens": normalized["cached_tokens"],
                            "reasoning_tokens": normalized["reasoning_tokens"]})
    if not records:
        return False
    if TokenTracker is not None:
        tracker = TokenTracker(model_name=model_name)
        for record in records:
            tracker.track({"usage": record})
        summary = tracker.to_dict()
        request_context["token_usage"] = tracker
    else:
        summary = {key: sum(record[key] for record in records) for key in records[0]}
        summary.update(requests=len(records), total_cost_usd=0.0)
    summary["usage_category"] = category
    request_context.setdefault("token_usage_history", []).append(summary)
    return True


def record_response_usage(response, request_context=None, model_name="", *, span=None, category="agent"):
    """Account once; optionally export native metrics on the owning model-call span.

    Never pass a request/agent aggregate span here. Customer framework model spans
    remain owned by their existing instrumentation.
    """
    usage = response_usage(response)
    recorded = record_usage([usage], request_context, model_name, category=category)
    rates = ({model_name: TokenTracker(model_name=model_name).pricing_per_million()}
             if TokenTracker is not None and usage is not None else {})
    export_native_model_usage(span, usage=usage, model_name=model_name, rates_by_model=rates)
    return recorded


class _UsageCaptureCallback(BaseCallbackHandler):
    """Capture every model result, including chains ending in output parsers."""

    def __init__(self):
        self.usages = []

    def on_llm_end(self, response, **kwargs):
        output = as_dict(getattr(response, "llm_output", None))
        usage = response_usage(output) or normalize_usage(output)
        if usage is not None:
            self.usages.append(usage)
            return
        for group in getattr(response, "generations", None) or []:
            for generation in group if isinstance(group, list) else [group]:
                message = getattr(generation, "message", None)
                usage = response_usage(message)
                if usage is None:
                    usage = normalize_usage(as_dict(getattr(message, "response_metadata", None)))
                if usage is not None:
                    self.usages.append(usage)
                    return


def _record_invocation_usage(callback, capture, result, request_context, model_name):
    metadata = getattr(callback, "usage_metadata", None) or {}
    for usages in (metadata.values(), capture.usages, [response_usage(result)]):
        if record_usage(usages, request_context, model_name):
            break


def invoke_with_usage_tracking(runnable, payload, request_context=None, model_name=""):
    """Invoke once; prefer standard metadata, then callback, then response usage."""
    from contextlib import nullcontext

    capture = _UsageCaptureCallback()
    manager = get_usage_metadata_callback() if get_usage_metadata_callback else nullcontext(None)
    with manager as callback:
        result = runnable.invoke(payload, config={"callbacks": [capture]})
    _record_invocation_usage(callback, capture, result, request_context, model_name)
    return result


async def ainvoke_with_usage_tracking(runnable, payload, request_context=None, model_name=""):
    """Use LangChain's native ainvoke with the same single-source accounting."""
    from contextlib import nullcontext

    capture = _UsageCaptureCallback()
    manager = get_usage_metadata_callback() if get_usage_metadata_callback else nullcontext(None)
    with manager as callback:
        result = await runnable.ainvoke(payload, config={"callbacks": [capture]})
    _record_invocation_usage(callback, capture, result, request_context, model_name)
    return result


# Registered once; the value is request-local and follows asyncio/to_thread context.
from contextvars import ContextVar
from contextlib import contextmanager

_target_usage_callback = ContextVar("agentops_target_usage", default=None)
_target_usage_hook_registered = False
_target_usage_hook_lock = threading.Lock()


class _TargetUsageCapture(_UsageCaptureCallback):
    def __init__(self):
        super().__init__()
        self.records = []
        self.started = set()
        self.accounted = set()
        self.finished = set()
        self.lock = threading.Lock()

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        with self.lock:
            self.started.add(run_id)

    def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        with self.lock:
            self.started.add(run_id)

    def on_llm_end(self, response, **kwargs):
        with self.lock:
            run_id = kwargs.get("run_id")
            if run_id is not None:
                if run_id in self.finished:
                    return
                self.finished.add(run_id)
            before = len(self.usages)
            super().on_llm_end(response, **kwargs)
            if len(self.usages) == before:
                return
            output = as_dict(getattr(response, "llm_output", None))
            model = output.get("model_name") or output.get("model")
            for group in getattr(response, "generations", None) or []:
                for generation in group if isinstance(group, list) else [group]:
                    metadata = as_dict(getattr(getattr(generation, "message", None), "response_metadata", None))
                    model = model or metadata.get("model_name") or metadata.get("model")
            self.records.append((model, self.usages[-1]))
            if run_id is not None:
                self.accounted.add(run_id)


@contextmanager
def capture_target_usage(state, config):
    """Observe local LangChain calls without changing the team's agent code.

    One callback per request records each model result once. Remote worker calls
    are excluded unless their framework explicitly reports usage separately.
    """
    global _target_usage_hook_registered
    options = (config.get("tracing") or {}).get("instrumentation") or {}
    if not options.get("enabled") or options.get("integration") != "langchain":
        yield
        return
    # Serving can initialize/reset tracing after model loading. Ensure the
    # processor exists at the invocation boundary, before any model span ends.
    from framework.observability.tracing import configure_openai_cost_fallback
    configure_openai_cost_fallback(config)
    from langchain_core.tracers.context import register_configure_hook
    with _target_usage_hook_lock:
        if not _target_usage_hook_registered:
            register_configure_hook(_target_usage_callback, inheritable=True)
            _target_usage_hook_registered = True
    capture = _TargetUsageCapture()
    token = _target_usage_callback.set(capture)
    try:
        yield
    finally:
        _target_usage_callback.reset(token)
        for model, usage in capture.records:
            record_usage([usage], state, model or (config.get("llm") or {}).get("endpoint", ""))
        missing = len(capture.started - capture.accounted)
        state.setdefault("usage_tags", {}).update({
            "agentops.usage.status": "partial" if missing or state.get("usage_tags", {}).get("agentops.usage.status") == "partial" else "complete",
            "agentops.usage.missing_local_model_calls": str(missing),
        })
        if capture.records:
            state.setdefault("usage_tags", {}).update({
                "agentops.usage.source": "provider_reported",
                "agentops.usage.scope": "observed_local_model_calls",
                "agentops.cost.kind": "configured_rate_estimate",
            })
