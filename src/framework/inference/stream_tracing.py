"""Cancellation-safe tracing at AgentOPS-owned synchronous stream boundaries.

MLflow 3.11's generator decorator does not close its upstream on GeneratorExit.
Use a scoped wrapper here; never patch the process-wide MLflow implementation.
"""
from functools import wraps


def trace_stream(function):
    """Trace an ordinary stream, explicitly owning upstream close and span end."""
    if getattr(function, "__agentops_close_safe__", False):
        return function
    raw = function
    # Preserve team decorators; remove only MLflow tracing/validation layers.
    while hasattr(raw, "__wrapped__") and "/mlflow/" in raw.__code__.co_filename.replace("\\", "/"):
        raw = raw.__wrapped__

    @wraps(raw)
    def stream(*args, **kwargs):
        import mlflow
        from mlflow.pyfunc import ResponsesAgent
        from mlflow.tracing.provider import safe_set_span_in_context
        span = mlflow.start_span_no_context(name="agentops." + raw.__qualname__, span_type="AGENT",
                                            parent_span=mlflow.get_current_active_span())
        inputs = dict(kwargs)
        if args:
            request = args[-1]
            inputs["request"] = request.model_dump(exclude_none=True) if hasattr(request, "model_dump") else str(type(request).__name__)
        span.set_inputs(inputs)
        iterator, outputs, completed = None, [], False
        try:
            with safe_set_span_in_context(span):
                iterator = iter(raw(*args, **kwargs))
            while True:
                try:
                    with safe_set_span_in_context(span):
                        event = next(iterator)
                except StopIteration:
                    completed = True
                    break
                outputs.append(event)
                yield event
        except GeneratorExit:
            span.set_attribute("agentops.stream.cancelled", True)
            raise
        except BaseException as error:
            span.set_attribute("agentops.stream.error_type", type(error).__name__)
            span.set_status("ERROR")
            raise
        finally:
            try:
                with safe_set_span_in_context(span):
                    if iterator is not None and hasattr(iterator, "close"):
                        iterator.close()
            finally:
                span.set_attribute("agentops.stream.completed", completed)
                try:
                    if completed:
                        span.set_outputs(ResponsesAgent.responses_agent_output_reducer(outputs))
                finally:
                    span.end()

    # ResponsesAgent must retain this owner rather than add another unsafe layer.
    stream.__mlflow_traced__ = True
    stream.__agentops_close_safe__ = True
    return stream


def target_stream(method, *args, **kwargs):
    """Adapt MLflow-decorated customer streams without mutating their classes."""
    if not getattr(method, "__mlflow_traced__", False):
        return method(*args, **kwargs)
    owner = getattr(method, "__self__", None)
    function = getattr(method, "__func__", method)
    traced = trace_stream(function)
    return traced(owner, *args, **kwargs) if owner is not None else traced(*args, **kwargs)
