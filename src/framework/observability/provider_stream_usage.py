"""Version-scoped provider metadata compatibility; no text or routing changes."""
from contextlib import closing
from functools import wraps
from importlib.metadata import PackageNotFoundError, version
from threading import Lock

_lock = Lock()


def cumulative_usage_chunks(chunks):
    """Convert ChatDatabricks 0.8 cumulative usage to LangChain additive usage.

    That provider repeats the final usage in a synthetic empty chunk. Forwarding
    both unchanged doubles native MLflow and callback totals. Keep all content,
    forwarding only increases in provider-reported counters.
    """
    previous = {}
    for chunk in chunks:
        message = chunk.message
        usage = message.usage_metadata
        if usage:
            delta = {}
            for key in ('input_tokens', 'output_tokens', 'total_tokens'):
                value = usage.get(key, 0)
                if not isinstance(value, int) or isinstance(value, bool) or value < previous.get(key, 0):
                    raise ValueError('Non-monotonic ChatDatabricks streaming usage')
                delta[key] = value - previous.get(key, 0)
            previous = dict(usage)
            message = message.model_copy(update={'usage_metadata': delta if any(delta.values()) else None})
            chunk = chunk.model_copy(update={'message': message})
        yield chunk


def configure_provider_stream_usage():
    """Apply only to the provider release verified by regression/live probes."""
    try:
        if version('databricks-langchain') != '0.8.0':
            return
    except PackageNotFoundError:
        return
    from databricks_langchain import ChatDatabricks
    with _lock:
        original = ChatDatabricks._stream
        if getattr(original, '__agentops_usage_normalized__', False):
            return

        @wraps(original)
        def stream(self, *args, **kwargs):
            with closing(original(self, *args, **kwargs)) as chunks:
                yield from cumulative_usage_chunks(chunks)

        stream.__agentops_usage_normalized__ = True
        ChatDatabricks._stream = stream
