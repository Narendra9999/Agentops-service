"""Serving-boundary ownership must not depend on garbage collection."""
from contextlib import closing
from functools import wraps
from types import SimpleNamespace
from unittest.mock import Mock

import mlflow
import pytest

from framework.inference.stream_tracing import trace_stream
from framework.observability.usage_tracking import _TargetUsageCapture


def test_stream_closes_retained_upstream_and_preserves_team_decorator():
    retained, closed, called = [], [], []

    def team_decorator(function):
        @wraps(function)
        def call(*args, **kwargs):
            called.append(True)
            iterator = function(*args, **kwargs)
            retained.append(iterator)  # Prevent GC from hiding missing close.
            return iterator
        return call

    @team_decorator
    def source():
        try:
            yield 'first'
            yield 'second'
        finally:
            closed.append(True)

    with closing(trace_stream(source)()) as stream:
        assert next(stream) == 'first'
    assert closed == [True] and called == [True]
    assert retained[0].gi_frame is None


def test_stream_finalizes_cancelled_span(monkeypatch):
    span = Mock()
    monkeypatch.setattr(mlflow, 'start_span_no_context', lambda **kwargs: span)
    monkeypatch.setattr('mlflow.tracing.provider.safe_set_span_in_context', lambda span: __import__('contextlib').nullcontext())

    @trace_stream
    def source():
        yield 'first'
        raise AssertionError('Cancellation must not resume the body')

    with closing(source()) as stream:
        next(stream)
    span.set_attribute.assert_any_call('agentops.stream.cancelled', True)
    span.set_attribute.assert_any_call('agentops.stream.completed', False)
    span.set_outputs.assert_not_called()
    span.end.assert_called_once()


def test_usage_capture_accounts_each_run_once_and_tracks_missing_calls():
    capture = _TargetUsageCapture()
    capture.on_chat_model_start({}, [], run_id='accounted')
    capture.on_chat_model_start({}, [], run_id='missing')
    response = SimpleNamespace(llm_output={'model': 'test', 'token_usage': {
        'prompt_tokens': 10, 'completion_tokens': 3, 'total_tokens': 13}}, generations=[])
    capture.on_llm_end(response, run_id='accounted')
    capture.on_llm_end(response, run_id='accounted')
    capture.on_llm_end(SimpleNamespace(llm_output={}, generations=[]), run_id='missing')
    assert len(capture.records) == 1
    assert capture.started - capture.accounted == {'missing'}


def test_provider_cumulative_usage_is_additive_once_and_preserves_content():
    from langchain_core.messages import AIMessageChunk
    from langchain_core.outputs import ChatGenerationChunk
    from framework.observability.provider_stream_usage import cumulative_usage_chunks
    usage = {'input_tokens': 13, 'output_tokens': 17, 'total_tokens': 30}
    chunks = [ChatGenerationChunk(message=AIMessageChunk(content='Hello')),
              ChatGenerationChunk(message=AIMessageChunk(content='!', usage_metadata=usage)),
              ChatGenerationChunk(message=AIMessageChunk(content='', usage_metadata=usage))]
    result = list(cumulative_usage_chunks(chunks))
    assert ''.join(c.text for c in result) == 'Hello!'
    assert sum(c.message.usage_metadata['total_tokens'] for c in result if c.message.usage_metadata) == 30
    assert chunks[-1].message.usage_metadata == usage  # Never mutate provider events.


def test_blocking_bridge_does_not_prefetch_into_uninterruptible_next():
    import asyncio
    import threading
    from contextlib import aclosing
    from framework.inference.async_runtime import iterate_blocking
    closed, unexpected_next = threading.Event(), threading.Event()

    def source():
        try:
            yield 'first'
            unexpected_next.set()
            raise AssertionError('No second next() was requested')
        finally:
            closed.set()

    async def scenario():
        async with aclosing(iterate_blocking(source)) as stream:
            assert await anext(stream) == 'first'
            await asyncio.sleep(.05)
            assert not unexpected_next.is_set()
        assert await asyncio.to_thread(closed.wait, 1)
    asyncio.run(scenario())


def test_nested_serving_bridges_close_target_without_prefetch():
    import asyncio
    import threading
    from contextlib import aclosing
    from framework.inference.async_runtime import iterate_blocking, iterate_async_sync
    closed, unexpected_next = threading.Event(), threading.Event()

    def source():
        try:
            yield 'first'
            unexpected_next.set()
            raise AssertionError('Public consumer never requested another chunk')
        finally:
            closed.set()

    async def bridge():
        async with aclosing(iterate_blocking(source)) as stream:
            async for event in stream:
                yield event

    with closing(iterate_async_sync(bridge)) as stream:
        assert next(stream) == 'first'
        assert not unexpected_next.wait(.05)
    assert closed.wait(1)


def test_agent_and_judge_usage_breakdown_sums_to_existing_totals():
    from framework.observability.usage_tracking import record_usage, emit_standard_trace_metrics
    import time
    state = {}
    record_usage([{'input_tokens': 10, 'output_tokens': 5}], state, 'test', category='agent')
    record_usage([{'input_tokens': 50, 'output_tokens': 2}], state, 'test', category='guardrail')
    tags = emit_standard_trace_metrics(time.time(), state)
    assert tags['agentops.tokens.total'] == '67'
    assert tags['agentops.tokens.agent.total'] == '15'
    assert tags['agentops.tokens.guardrail.total'] == '52'
    assert tags['agentops.llm_requests'] == '2'
    assert tags['agentops.llm_requests.guardrail'] == '1'
