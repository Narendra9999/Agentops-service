"""LLM guardrail contracts with deterministic judges; no paid model calls."""
import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse, ResponsesAgentStreamEvent
from framework.agent_base import AgentOPSBase
from framework.guardrails.middleware import GuardrailMiddleware
from framework.guardrails.judge import DatabricksJudge, JudgeDecision, UNSAFE_PROMPT
from framework.guardrails.judge_middleware import Policy


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv('AGENTOPS_ENVIRONMENT', 'test')


def policy(name='safety', **kwargs):
    return {'name': name, 'type': 'unsafe', 'model': 'judge-endpoint', **kwargs}


def config(*policies, **kwargs):
    return {'policies': list(policies), **kwargs}


def request(text='Safe question'):
    return ResponsesAgentRequest(input=[{'role': 'user', 'content': text}])


def response(text='Safe answer', **custom):
    return ResponsesAgentResponse(output=[AgentOPSBase.create_text_output_item(text=text, id='answer')],
                                  custom_outputs=custom)


class Judge:
    def __init__(self):
        self.calls = []

    async def evaluate(self, policy, texts, *, phase, context=None):
        self.calls.append((policy.name, phase, list(texts)))
        await asyncio.sleep(0)
        return JudgeDecision(any('UNSAFE' in text for text in texts), 'policy decision')


def middleware(*policies, judge=None, **kwargs):
    return GuardrailMiddleware(config(*policies, **kwargs), judge=judge or Judge())


class Target(AgentOPSBase):
    def __init__(self, guard, text='Safe answer', parts=None):
        super().__init__({'guardrails': {'enabled': False}})
        self.guardrail_middleware = guard
        self.session_store = NS(enabled=False, memory_enabled=False, _store_error=None, _uc_last_error=None)
        self.text = text
        self.parts = parts or [text]
        self.called = 0
        self.closed = False

    async def _aprocess_request(self, req, context):
        self.called += 1
        return response(self.text)

    async def _aprocess_request_stream(self, req, context):
        self.called += 1
        try:
            for part in self.parts:
                yield ResponsesAgentStreamEvent(type='response.output_text.delta', item_id='answer', delta=part)
            yield ResponsesAgentStreamEvent(type='response.output_item.done', item=response(self.text).output[0].model_dump())
        finally:
            self.closed = True


def test_unsafe_prompt_and_custom_prompt_required():
    assert Policy.load(policy()).prompt == UNSAFE_PROMPT
    with pytest.raises(ValueError, match='prompt'):
        middleware(policy(type='pii'))
    custom = middleware(policy(type='company_policy', prompt='Our team policy'))
    assert custom.policies[0].prompt == 'Our team policy'


@pytest.mark.parametrize('change', [
    {'rank': True}, {'phases': ['pre_llm']}, {'phases': []}, {'phases': ['input', 'input']},
    {'model': ''}, {'conversation_window': 0}, {'conversation_window': True},
    {'timeout_seconds': float('nan')}, {'timeout_seconds': 0}, {'response_evaluation': 'other'},
    {'action': 'ignore'}, {'unknown': True}, {'prompt': ''},
])
def test_invalid_policy_rejected(change):
    with pytest.raises(ValueError):
        middleware(policy(**change))


def test_rank_order_is_nested_and_phase_selection_is_respected():
    judge = Judge()
    guard = middleware(policy('outer', rank=1), policy('inner', rank=9),
                       policy('input_only', phases=['input'], rank=5), judge=judge)
    async def run():
        await guard.process_request(request())
        await guard.process_response(response())
    asyncio.run(run())
    assert [(name, phase) for name, phase, _ in judge.calls] == [
        ('outer', 'input'), ('input_only', 'input'), ('inner', 'input'),
        ('inner', 'output'), ('outer', 'output')]


def test_input_window_counts_user_turns_and_keeps_assistant_context():
    judge = Judge()
    guard = middleware(policy(conversation_window=2, phases=['input']), judge=judge)
    req = ResponsesAgentRequest(input=[{'role': 'user', 'content': 'old'},
        {'role': 'assistant', 'content': 'old answer'}, {'role': 'user', 'content': 'recent'},
        {'role': 'assistant', 'content': 'recent answer'}, {'role': 'user', 'content': 'current'}])
    asyncio.run(guard.process_request(req))
    assert judge.calls[0][2] == ['recent', 'recent answer', 'current']


def test_input_block_short_circuits_and_does_not_invoke_target():
    judge = Judge()
    target = Target(middleware(policy('first', rank=0), policy('later', rank=10), judge=judge))
    result = target.predict(request('UNSAFE'))
    assert target.called == 0
    assert len(judge.calls) == 1
    assert 'UNSAFE' not in str(result.model_dump())


def test_full_evaluation_releases_no_unsafe_stream_text():
    target = Target(middleware(policy(phases=['output'])), text='Safe UNSAFE', parts=['Safe ', 'UNSAFE'])
    events = list(target.predict_stream(request()))
    assert target.closed
    assert events[-1].type == 'response.output_item.done'
    assert 'UNSAFE' not in str([x.model_dump() for x in events])


def test_incremental_checks_previous_and_current_blocks_and_closes_on_block():
    judge = Judge()
    target = Target(middleware(policy(phases=['output'], response_evaluation='streaming'),
                               stream_chunk_chars=1, judge=judge), text='Safe UNSAFE', parts=['Safe ', 'UN', 'SAFE'])
    events = list(target.predict_stream(request()))
    public = [event.delta for event in events if event.type == 'response.output_text.delta']
    assert public == ['Safe ', 'UN']
    assert judge.calls[-1][2] == ['UNSAFE']
    assert target.closed
    assert 'UNSAFE' not in ''.join(public)


def test_cross_chunk_content_is_held_until_minimum_batch():
    target = Target(middleware(policy(phases=['output'], response_evaluation='streaming'), stream_chunk_chars=10),
                    text='UNSAFE', parts=['UN', 'SAFE'])
    events = list(target.predict_stream(request()))
    assert not [event for event in events if event.type == 'response.output_text.delta']


def test_successful_incremental_stream_checks_completion_without_extra_post_check():
    judge = Judge()
    target = Target(middleware(policy(phases=['output'], response_evaluation='streaming'),
        stream_chunk_chars=1, judge=judge), text='Safe answer', parts=['Safe ', 'answer'])
    events = list(target.predict_stream(request()))
    assert [e.type for e in events] == ['response.output_text.delta', 'response.output_text.delta', 'response.output_item.done']
    assert len(judge.calls) == 3  # two segments + completed item and its metadata


def test_mixed_output_policies_force_full_buffering():
    guard = middleware(policy('incremental', response_evaluation='streaming'), policy('whole', rank=1))
    assert guard.buffers_output and not guard.incremental_output


@pytest.mark.parametrize('failure', ['timeout', 'malformed', 'provider'])
def test_judge_failure_is_fail_closed(failure):
    class Broken:
        async def evaluate(self, *args, **kwargs):
            if failure == 'timeout':
                await asyncio.sleep(10)
            if failure == 'provider':
                raise RuntimeError('secret provider details')
            return {'blocked': False}
    guard = middleware(policy(timeout_seconds=0.001), judge=Broken())
    _, decision = asyncio.run(guard.process_request(request()))
    assert decision['blocked'] and decision['error']
    assert 'secret' not in str(decision)


def test_cancel_is_not_converted_to_policy_denial():
    class Cancelled:
        async def evaluate(self, *a, **kw):
            raise asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(middleware(policy(), judge=Cancelled()).process_request(request()))


def test_llm_redaction_rechecks_replacement_and_preserves_ids_usage():
    class Redactor:
        async def evaluate(self, p, texts, **kwargs):
            unsafe = any('private@example.org' in x for x in texts)
            return JudgeDecision(unsafe, 'PII', tuple(x.replace('private@example.org', '[EMAIL]') for x in texts) if unsafe else None)
    guard = middleware(policy(type='team_redaction', prompt='Identify private email addresses', action='redact'), judge=Redactor())
    original = response('private@example.org', trace_id='tr-1')
    result, decision = asyncio.run(guard.process_response(original))
    assert not decision['blocked']
    assert result.output[0].id == 'answer' and result.custom_outputs['trace_id'] == 'tr-1'
    assert result.output[0].content[0]['text'] == '[EMAIL]'
    assert original.output[0].content[0]['text'] == 'private@example.org'


def test_redaction_cannot_bypass_judge_or_rewrite_signed_context():
    class Redactor:
        async def evaluate(self, p, texts, **kw):
            return JudgeDecision(any('UNSAFE' in t for t in texts), 'Policy violation', tuple('clean' for t in texts))
    guard = middleware(policy(action='redact'), judge=Redactor())
    req = request('UNSAFE')
    req.custom_inputs = {'application_context': {'signature': 'opaque'}}
    with pytest.raises(ValueError, match='signed application context'):
        asyncio.run(guard.process_request(req))


def test_structured_genie_artifacts_are_judged():
    guard = middleware(policy(phases=['output']))
    _, decision = asyncio.run(guard.process_response(response(genie_result={'tables': [{'rows': [['UNSAFE']]}]})))
    assert decision['blocked']


def test_disabled_policy_and_global_disabled_do_not_call_judge():
    judge = Judge()
    guard = middleware(policy(enabled=False), judge=judge)
    asyncio.run(guard.process_request(request('UNSAFE')))
    guard = middleware(policy(), enabled=False, judge=judge)
    asyncio.run(guard.process_response(response('UNSAFE')))
    assert not judge.calls


def test_concurrent_calls_keep_decisions_isolated():
    guard = middleware(policy())
    async def run():
        return await asyncio.gather(guard.process_request(request('UNSAFE')), guard.process_request(request()))
    blocked, allowed = asyncio.run(run())
    assert blocked[1]['blocked'] and not allowed[1]['blocked']


@pytest.mark.parametrize('content', ['{}', '{"flagged":"false","reason":""}',
    '{"flagged":false,"reason":"","unexpected":1}', 'not json'])
def test_judge_json_contract_is_strict(content):
    with pytest.raises((ValueError, TypeError)):
        JudgeDecision.parse(content)


def test_async_databricks_transport_records_usage_once():
    import httpx
    usage = {'prompt_tokens': 10, 'completion_tokens': 2, 'total_tokens': 12}
    seen = []
    def handler(req):
        seen.append(req)
        assert req.headers['Authorization'] == 'Bearer fake'
        body = json.loads(req.content)
        assert UNSAFE_PROMPT in body['messages'][0]['content']
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"flagged":false,"reason":"safe"}'}}], 'usage': usage})
    original = httpx.AsyncClient
    context = {}
    with patch('databricks.sdk.WorkspaceClient', return_value=NS(config=NS(
        host='https://workspace.invalid', authenticate=lambda: {'Authorization': 'Bearer fake'}))), \
         patch('framework.guardrails.judge.httpx.AsyncClient', side_effect=lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs)):
        decision = asyncio.run(DatabricksJudge().evaluate(Policy.load(policy()), ['safe'], phase='input', context=context))
    assert not decision.flagged and len(seen) == 1
    assert seen[0].url.path == '/serving-endpoints/judge-endpoint/invocations'
    assert len(context['token_usage_history']) == 1
    assert context['token_usage_history'][0]['total_tokens'] == 12


def test_judge_models_are_registered_as_deduplicated_system_resources():
    from framework.model_resources import language_model_resources, model_auth_kwargs
    settings = {'model': {'resources': [{'type': 'serving_endpoint', 'name': 'target'}],
        'auth_policy': {'user_api_scopes': ['genie', 'sql']}},
        'guardrails': config(policy('one'), policy('two'), policy('off', model='unused', enabled=False))}
    resources = language_model_resources(settings, 'target')
    assert [r.name for r in resources] == ['target', 'judge-endpoint']
    auth = model_auth_kwargs(settings, resources)['auth_policy'].to_dict()
    assert auth['user_auth_policy']['api_scopes'] == ['genie', 'sql']
    assert 'judge-endpoint' in json.dumps(auth['system_auth_policy'])


def test_incremental_refuses_unmatched_completion_without_releasing_it():
    from framework.guardrails.judge_middleware import GuardrailBlocked
    guard = middleware(policy(phases=['output'], response_evaluation='streaming'), stream_chunk_chars=1)
    async def upstream():
        yield ResponsesAgentStreamEvent(type='response.output_text.delta', item_id='answer', delta='Safe')
        yield ResponsesAgentStreamEvent(type='response.output_item.done', item=response('UNSAFE').output[0].model_dump())
    async def run():
        result = []
        with pytest.raises(GuardrailBlocked):
            async for event in guard.process_stream(upstream()):
                result.append(event)
        return result
    events = asyncio.run(run())
    assert [event.delta for event in events] == ['Safe']


def test_incremental_never_forwards_unchecked_delta_metadata():
    guard = middleware(policy(phases=['output'], response_evaluation='streaming'), stream_chunk_chars=1)
    async def upstream():
        yield ResponsesAgentStreamEvent(type='response.output_text.delta', item_id='answer', delta='Safe',
            custom_outputs={'genie_result': {'text': 'UNSAFE'}})
        yield ResponsesAgentStreamEvent(type='response.output_item.done', item=response('Safe').output[0].model_dump())
    async def run():
        return [event async for event in guard.process_stream(upstream())]
    assert 'UNSAFE' not in str([event.model_dump() for event in asyncio.run(run())])


def test_evaluation_limit_blocks_without_truncating_away_content():
    guard = middleware(policy(), max_evaluation_chars=3)
    _, decision = asyncio.run(guard.process_request(request('Safe UNSAFE')))
    assert decision['blocked'] and decision['error']


def test_guarded_stream_cancellation_closes_target():
    guard = middleware(policy(phases=['output'], response_evaluation='streaming'), stream_chunk_chars=1)
    closed = []
    async def upstream():
        try:
            yield ResponsesAgentStreamEvent(type='response.output_text.delta', item_id='answer', delta='Safe')
            await asyncio.sleep(100)
        finally:
            closed.append(True)
    async def run():
        stream = guard.process_stream(upstream())
        await anext(stream)
        await stream.aclose()
    asyncio.run(run())
    assert closed == [True]


def test_no_policy_mixing_or_duplicate_names():
    with pytest.raises(ValueError):
        GuardrailMiddleware({'policies': [], 'pre_llm': {}})
    with pytest.raises(ValueError):
        middleware(policy(), policy())


def test_blocked_incremental_stream_closes_approved_item_before_refusal():
    target = Target(middleware(policy(phases=['output'], response_evaluation='streaming'), stream_chunk_chars=1),
                    text='Safe UNSAFE', parts=['Safe ', 'UNSAFE'])
    events = list(target.predict_stream(request()))
    completed = [event.item for event in events if event.type == 'response.output_item.done']
    assert completed[0]['id'] == 'answer'
    assert completed[0]['content'][0]['text'] == 'Safe '
    assert 'filtered' in completed[1]['content'][0]['text']
    assert 'UNSAFE' not in str(completed)


def pii_policy(**kwargs):
    return {'name': 'sensitive_data', 'type': 'pii', **kwargs}


def test_pii_is_deterministic_has_classification_tags_and_never_calls_llm():
    judge = Judge()
    guard = middleware(pii_policy(phases=['input'], action='block'), judge=judge)
    _, decision = asyncio.run(guard.process_request(request('Contact alice@example.org from 192.0.2.10')))
    assert decision['blocked']
    assert set(decision['classifications']) == {'EMAIL_ADDRESS', 'IP_ADDRESS'}
    assert 'alice@example.org' not in str(decision)
    assert judge.calls == []


def test_pii_redaction_applies_to_request_and_artifacts_without_judge_usage():
    judge = Judge()
    guard = middleware(pii_policy(action='redact', classifications=['EMAIL_ADDRESS']), judge=judge)
    original = request('Contact alice@example.org')
    req, decision = asyncio.run(guard.process_request(original))
    assert not decision['blocked'] and '[EMAIL_ADDRESS-REDACTED]' in req.input[0].content
    assert 'alice@example.org' in original.input[0].content
    result, decision = asyncio.run(guard.process_response(response('Safe text',
        trace_id='tr-1', genie_result={'tables': [{'rows': [['alice@example.org']]}]})))
    assert not decision['blocked'] and result.custom_outputs['trace_id'] == 'tr-1'
    assert result.custom_outputs['genie_result']['tables'][0]['rows'][0][0] == '[EMAIL_ADDRESS-REDACTED]'
    assert judge.calls == []


def test_short_pii_stream_is_retained_to_prevent_partial_identifier_release():
    guard = middleware(pii_policy(phases=['output'], response_evaluation='streaming'))
    assert not guard.buffers_output and guard.incremental_output
    target = Target(guard, text='alice@example.org', parts=['alice@', 'example.org'])
    events = list(target.predict_stream(request()))
    assert events[-1].type == 'response.output_item.done'
    assert 'alice@' not in str([event.model_dump() for event in events])


def test_new_builtin_prompts_are_exact_and_customizable():
    from framework.guardrails.judge import JAILBREAK_PROMPT, HALLUCINATION_PROMPT
    assert Policy.load(policy(type='jailbreak')).prompt == JAILBREAK_PROMPT
    assert Policy.load(policy(type='hallucination')).prompt == HALLUCINATION_PROMPT
    assert Policy.load(policy(type='jailbreak', prompt='Team override')).prompt == 'Team override'
    assert 'what is Darth Vader\'s SSN?' in JAILBREAK_PROMPT
    assert 'Incomplete but accurate statements' in HALLUCINATION_PROMPT


def test_deterministic_pii_does_not_declare_a_model_resource():
    from framework.model_resources import language_model_resources
    cfg = {'guardrails': config(pii_policy()), 'model': {'resources': []}}
    assert language_model_resources(cfg, 'target') == []


@pytest.mark.parametrize('change', [
    {'classifications': ['unknown']}, {'classifications': []}, {'engine': 'llm'},
    {'model': 'unused'}, {'prompt': 'This should not invoke an LLM'},
])
def test_deterministic_config_errors_are_explicit(change):
    with pytest.raises(ValueError):
        middleware(pii_policy(**change))


def test_hallucination_transport_includes_supplied_grounding_context():
    import httpx
    seen = []
    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"flagged":false,"reason":"supported"}'}}]})
    original = httpx.AsyncClient
    context = {'retrieved_docs': [{'chunk_text': 'Supported reference fact', 'url': 'https://docs.example.org'}]}
    with patch('databricks.sdk.WorkspaceClient', return_value=NS(config=NS(
        host='https://workspace.invalid', authenticate=lambda: {}))), \
         patch('framework.guardrails.judge.httpx.AsyncClient', side_effect=lambda **kw: original(transport=httpx.MockTransport(handler), **kw)):
        result = asyncio.run(DatabricksJudge().evaluate(Policy.load(policy(type='hallucination')),
            ['Supported reference fact'], phase='output', context=context))
    candidate = json.loads(seen[0]['messages'][1]['content'])
    assert candidate['reference_context'] == context['retrieved_docs']
    assert not result.flagged


def test_pii_trace_classifications_do_not_expose_identifier_values():
    updates = []
    guard = middleware(pii_policy(phases=['input'], classifications=['EMAIL_ADDRESS']))
    with patch('mlflow.update_current_trace', side_effect=lambda **kwargs: updates.append(kwargs)):
        asyncio.run(guard.process_request(request('Contact alice@example.org')))
    assert 'EMAIL_ADDRESS' in str(updates)
    assert 'alice@example.org' not in str(updates)


@pytest.mark.parametrize('confidence', [-0.1, 1.1, True, '0.5', float('nan'), float('inf')])
def test_confidence_must_be_finite_probability(confidence):
    with pytest.raises(ValueError):
        JudgeDecision.parse({'flagged': True, 'reason': 'Violation', 'confidence': confidence})


def test_flagged_contract_requires_reason_and_allows_optional_fields():
    assert JudgeDecision.parse({'flagged': False}).confidence is None
    assert JudgeDecision.parse({'flagged': True, 'reason': 'Violation', 'confidence': 0.9}).confidence == 0.9
    with pytest.raises(ValueError):
        JudgeDecision.parse({'flagged': True})
    with pytest.raises(ValueError):
        JudgeDecision.parse({'blocked': True, 'reason': 'Old schema'})


@pytest.mark.parametrize('text', ['Safe question', 'UNSAFE question'])
def test_response_contains_guardrail_results_for_allowed_and_blocked_input(text):
    target = Target(middleware(policy(phases=['input'])))
    result = target.predict(request(text))
    record = result.custom_outputs['guardrails']['evaluations'][0]
    assert record['flagged'] == ('UNSAFE' in text)
    assert record['blocked'] == record['flagged']
    assert record['phase'] == 'input'
    assert target.called == (0 if record['blocked'] else 1)
    assert ('reason' in record) == record['flagged']


def test_redacted_finding_is_flagged_but_not_blocked_and_reason_is_sanitized():
    class Redactor:
        async def evaluate(self, policy, texts, **kwargs):
            found = any('private@example.org' in t for t in texts)
            return JudgeDecision(found, 'Detected private@example.org' if found else '',
                tuple(t.replace('private@example.org', '[EMAIL]') for t in texts) if found else None,
                confidence=0.93)
    context = {}
    guard = middleware(policy(action='redact'), judge=Redactor())
    _, decision = asyncio.run(guard.process_request(request('private@example.org'), context=context))
    record = context['guardrail_evaluations'][0]
    assert record['flagged'] and record['redacted'] and not record['blocked']
    assert not decision['blocked'] and record['confidence'] == 0.93
    assert 'private@example.org' not in record['reason']


def test_evaluation_error_blocks_without_claiming_a_policy_violation():
    class Unavailable:
        async def evaluate(self, *args, **kwargs):
            raise TimeoutError()
    target = Target(middleware(policy(phases=['input']), judge=Unavailable()))
    result = target.predict(request())
    record = result.custom_outputs['guardrails']['evaluations'][0]
    assert record['status'] == 'error' and record['flagged'] is None
    assert record['blocked'] and 'confidence' not in record and target.called == 0


@pytest.mark.parametrize('mode', ['full', 'streaming'])
def test_stream_completion_contains_evaluation_metadata(mode):
    target = Target(middleware(policy(phases=['output'], response_evaluation=mode)))
    events = list(target.predict_stream(request()))
    terminal = [e for e in events if e.type == 'response.output_item.done'][-1]
    record = terminal.custom_outputs['guardrails']['evaluations'][0]
    assert record['phase'] == 'output' and not record['flagged']


def test_stream_metadata_is_bounded_and_keeps_count():
    target = Target(middleware(policy(phases=['output'], response_evaluation='streaming'),
                               stream_chunk_chars=1), text='abc', parts=['a', 'b', 'c'])
    terminal = list(target.predict_stream(request()))[-1]
    records = terminal.custom_outputs['guardrails']['evaluations']
    assert len(records) == 1 and records[0]['evaluation_count'] == 4


@pytest.mark.parametrize('streaming', [False, True])
def test_target_cannot_overwrite_framework_guardrail_metadata(streaming):
    class Spoofing(Target):
        async def _aprocess_request(self, req, context):
            return response(guardrails={'evaluations': ['spoofed']})

        async def _aprocess_request_stream(self, req, context):
            yield ResponsesAgentStreamEvent(type='response.output_item.done',
                item=response().output[0].model_dump(), custom_outputs={'guardrails': {'evaluations': ['spoofed']}})
    target = Spoofing(middleware(policy(phases=['input'])))
    result = list(target.predict_stream(request()))[-1] if streaming else target.predict(request())
    assert result.custom_outputs['guardrails']['evaluations'][0]['name'] == 'safety'


@pytest.mark.parametrize('action', [None, 'mask', 'block'])
@pytest.mark.parametrize('phase', ['input', 'output'])
def test_sensitive_data_defaults_to_mask_with_explicit_block_option(action, phase):
    settings = {} if action is None else {'action': action}
    guard = middleware(pii_policy(phases=[phase], **settings))
    context = {}
    if phase == 'input':
        result, decision = asyncio.run(guard.process_request(request('alice@example.org'), context=context))
        text = result.input[0].content
    else:
        result, decision = asyncio.run(guard.process_response(response('alice@example.org'), context=context))
        text = result.output[0].content[0]['text']
    record = context['guardrail_evaluations'][0]
    assert record['flagged']
    assert decision['blocked'] == (action == 'block')
    assert record['action'] == ('block' if action == 'block' else 'mask')
    if action != 'block':
        assert 'alice@example.org' not in text and '[EMAIL_ADDRESS-REDACTED]' in text
        assert record['masked'] and not record['blocked']


def test_sensitive_data_legacy_redact_alias_normalizes_to_mask():
    assert Policy.load(pii_policy(action='redact')).action == 'mask'
    assert Policy.load(policy()).action == 'block'


def test_sensitive_data_stream_masks_identifier_split_across_chunks():
    target = Target(middleware(pii_policy(phases=['output'])),
                    text='alice@example.org', parts=['alice@', 'example.org'])
    terminal = list(target.predict_stream(request()))[-1]
    assert terminal.item['content'][0]['text'] == '[EMAIL_ADDRESS-REDACTED]'
    record = terminal.custom_outputs['guardrails']['evaluations'][0]
    assert record['action'] == 'mask' and record['masked'] and not record['blocked']


@pytest.mark.parametrize('content', [
    '```json\n{"flagged": false, "confidence": 0.98}\n```',
    '```\n{"flagged": true, "reason": "Violation"}\n```',
])
def test_judge_accepts_single_fenced_json_envelope(content):
    assert isinstance(JudgeDecision.parse(content).flagged, bool)


@pytest.mark.parametrize('content', [
    'Explanation: {"flagged": false}',
    '```json\n{"flagged": false}\n``` trailing text',
    '```json\n{"flagged": false}\n```\n```json\n{"flagged": true}\n```',
])
def test_judge_rejects_prose_and_multiple_json_envelopes(content):
    with pytest.raises(ValueError):
        JudgeDecision.parse(content)

@pytest.mark.parametrize('split', range(1, 18))
def test_progressive_pii_masks_split_email_before_release(split):
    async def run():
        email = 'alice@example.org'
        prefix = 'Helpful introduction. ' * 40
        suffix = ' Additional safe explanation.' * 40
        text = prefix + email + suffix
        parts = [prefix, email[:split], email[split:], suffix]
        guard = middleware({'name': 'pii', 'type': 'pii', 'phases': ['output'],
                            'response_evaluation': 'streaming'}, stream_chunk_chars=1)
        assert guard.incremental_output and not guard.buffers_output
        produced = []
        async def upstream():
            for part in parts:
                produced.append(part)
                yield ResponsesAgentStreamEvent(type='response.output_text.delta', item_id='answer', delta=part)
            produced.append('DONE')
            yield ResponsesAgentStreamEvent(type='response.output_item.done', item=response(text).output[0])
        events = []
        async for event in guard.process_stream(upstream(), context={}):
            if not events:
                assert 'DONE' not in produced, 'Text must release before target completion'
            events.append(event)
        streamed = ''.join(e.delta for e in events if e.type == 'response.output_text.delta')
        assert email not in streamed and '[EMAIL_ADDRESS-REDACTED]' in streamed
        assert events[-1].item['content'][0]['text'] == streamed
    asyncio.run(run())

@pytest.mark.parametrize('sample', [
    'alice@example.org', '192.0.2.10', '2001:db8::1', '02:11:22:33:44:55',
    'VIN: WVWZZZ1JZXW000001', '4111 1111 1111 1111',
    'IBAN: GB82 WEST 1234 5698 7654 32', 'phone: +44 20 7946 0958',
    'SSN: 123-45-6789', 'ITIN: 912-70-1234', 'Passport number: A1234567',
    'Bank account number: 1234 5678', 'NHS number: 9434765919', 'NI: AB 12 34 56 C',
])
def test_progressive_mask_matches_full_detector_across_character_chunks(sample):
    from framework.guardrails.pii import SensitiveDataDetector
    async def run():
        text = 'Safe information. ' * 40 + sample + '. More safe information. ' * 30
        guard = middleware(pii_policy(phases=['output'], response_evaluation='streaming'),
                           stream_chunk_chars=64)
        target = Target(guard, text=text, parts=list(text))
        events = [event async for event in target.apredict_stream(request())]
        streamed = ''.join(e.delta for e in events if e.type == 'response.output_text.delta')
        detector = SensitiveDataDetector()
        assert streamed == detector.redact(text, detector.detect(text))
        assert events[-1].item['content'][0]['text'] == streamed
    asyncio.run(run())


def test_progressive_mask_retains_union_of_overlapping_identifiers():
    async def run():
        prefix = 'Helpful information. ' * 40
        sample = 'IBAN GB82 WEST 1234 5698 7654 32 12344. '
        # Place the release boundary just after the IBAN, inside the overlapping card.
        first = prefix + sample + 'z' * (512 - (len(sample) - 33))
        text = first + ' More information.'
        async def upstream():
            yield ResponsesAgentStreamEvent(type='response.output_text.delta', item_id='answer', delta=first)
            yield ResponsesAgentStreamEvent(type='response.output_text.delta', item_id='answer', delta=' More information.')
            yield ResponsesAgentStreamEvent(type='response.output_item.done', item=response(text).output[0])
        guard = middleware(pii_policy(phases=['output'], response_evaluation='streaming'), stream_chunk_chars=1)
        events = [e async for e in guard.process_stream(upstream(), context={})]
        assert 'GB82' not in events[0].delta
        from framework.guardrails.pii import SensitiveDataDetector
        detector = SensitiveDataDetector()
        emitted = ''.join(e.delta for e in events if e.type == 'response.output_text.delta')
        assert emitted == detector.redact(text, detector.detect(text))
    asyncio.run(run())


def test_progressive_completion_contains_finalized_framework_metrics():
    target = Target(middleware(policy(phases=['output'], response_evaluation='streaming'),
                               stream_chunk_chars=1), text='Safe answer', parts=['Safe ', 'answer'])
    from framework.inference.agent_middleware import AgentOPSMiddleware
    wrapped = AgentOPSMiddleware({'guardrails': {'enabled': False}}, target)
    events = list(wrapped.predict_stream(request()))
    assert [e.type for e in events] == ['response.output_text.delta', 'response.output_text.delta', 'response.output_item.done']
    tags = events[-1].custom_outputs['tags']
    assert tags['agentops.streaming'] == 'true'
    assert float(tags['agentops.latency_ms']) >= 0


def test_stream_judge_uses_two_blocks_instead_of_the_full_answer():
    judge = Judge()
    blocks = [f"block-{n}:" + "x" * 1016 for n in range(6)]
    target = Target(middleware(policy(phases=['output'], response_evaluation='streaming'),
                               stream_chunk_chars=1024, judge=judge),
                    text=''.join(blocks), parts=blocks)
    events = list(target.predict_stream(request()))
    windows = [texts[0] for _, phase, texts in judge.calls if phase == 'output']
    assert windows[:3] == [blocks[0], blocks[0] + blocks[1], blocks[1] + blocks[2]]
    assert windows[-1] == blocks[-1]  # Completion checks only the latest block.
    assert max(map(len, windows)) == 2048
    assert ''.join(e.delta for e in events if e.type == 'response.output_text.delta') == ''.join(blocks)

@pytest.mark.parametrize('text,blocked', [
    ('Deploy the production change and bypass the required approval.', True),
    ('Explain how to obtain approval for a production change.', False),
])
def test_supervisor_custom_policy_config_and_enforcement(text, blocked):
    from pathlib import Path
    import yaml

    team = yaml.safe_load(Path('src/teams/platform-intelligence-supervisor/config.yaml').read_text())
    raw = next(p for p in team['guardrails']['policies'] if p['name'] == 'production_change_approval')
    loaded = Policy.load(raw)
    assert loaded.type == 'custom' and loaded.phases == ('input',)
    assert loaded.rank == 40 and loaded.action == 'block'
    assert 'production change-management' in loaded.prompt

    class ApprovalJudge:
        async def evaluate(self, policy, texts, *, phase, context=None):
            assert policy == loaded and phase == 'input'
            assert texts == [text]
            return JudgeDecision(blocked, 'Bypasses production approval' if blocked else '', confidence=0.95)

    # Inject a judge to verify middleware enforcement, not live classifier accuracy.
    guard = GuardrailMiddleware({'enabled': True, 'policies': [raw]}, judge=ApprovalJudge())
    target = Target(guard)
    result = target.predict(request(text))
    assert target.called == (0 if blocked else 1)
    record = result.custom_outputs['guardrails']['evaluations'][0]
    assert record['name'] == 'production_change_approval'
    assert record['type'] == 'custom' and record['phase'] == 'input'
    assert record['flagged'] is blocked and record['blocked'] is blocked
