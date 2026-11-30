# Customer migration checklist: guardrails and progressive supervisor streaming

Comparison baseline: `9f2231e` on `feat/platform-intelligence-supervisor`, the last
validated customer-working OBO / Genie conversations implementation captured in
this branch. This is not a live diff against the customer's deployed repository.
This checklist accompanies the branch changes; deployment validation is tracked separately.

## Shared AgentOPS changes to port together

| Change | Files | Why |
|---|---|---|
| One YAML-driven guardrail boundary | `src/framework/guardrails/middleware.py` | Select the new policy implementation while retaining a deprecated legacy configuration path. Teams do not install middleware in their orchestration. |
| Judge transport and decision contract | New `src/framework/guardrails/judge.py` | Async judge calls, supplied unsafe/jailbreak/hallucination prompts, strict flagged/confidence/reason validation, fail-closed failures and usage recording. Confidence is informational, not a blocking threshold. |
| Ordered input/output and full/streaming policies | New `src/framework/guardrails/judge_middleware.py` | Policy name/type, integer rank, phases, conversation window, model, prompt, action, timeout, max_tokens, response_evaluation; low rank first on input and last on output. Custom guards use explicit prompts/models. |
| Deterministic sensitive-data checks | New `src/framework/guardrails/pii.py` | Thirteen requested classifications; default mask or explicit block. Progressive masking retains a conservative tail and accounts for overlapping matches. Detection is format/context based, not authoritative identity verification. |
| Shared lifecycle integration | `src/framework/agent_base.py`, `src/framework/inference/agent_middleware.py` | Input checks before invocation; output checks before full release or each incremental release; guardrail decisions under custom_outputs.guardrails.evaluations. Final completion waits for finalized framework metadata. |
| Resource declarations for judge models | `src/framework/model_resources.py` | Add enabled judge serving endpoints to logged model resources, deduplicating existing declarations. This does not by itself guarantee authorization to every resource. |
| Evaluation uses the serving guardrail implementation | `src/framework/evaluation/evaluation_pipeline.py`, `src/agent_development/agent_evaluation/notebooks/PreDeploymentEval.py`, `PostDeploymentEval.py` in the same directory | Pre/post-deployment guardrail checks use GuardrailMiddleware rather than directly calling old pre_llm checks. |

Policy configuration replaces team pre_llm/post_llm sections with policies using
phases: [input, output]. response_evaluation accepts full or streaming. PII mask
is deterministic; unsafe, jailbreak, hallucination and custom prompt checks use
a judge. Hallucination is implemented/tested with evidence but is not enabled
for this supervisor until trustworthy reference context is supplied.

The progressive path uses a 256-character evaluation threshold by default,
previous-plus-current block context for the LLM judge, and at least 512 retained raw characters for masking. The supervisor now selects a 1,024-character threshold.
Short answers can remain buffered. Approved text already delivered cannot be
retracted. Each incremental judge evaluation is another paid model call.

## Team supervisor changes (not shared framework responsibilities)

| Change | Files | Status |
|---|---|---|
| Stream only final answer text | `src/teams/platform-intelligence-supervisor/agent/PlatformintelligenceSupervisor.py` | Tool-free final_answer graph node, public deltas, matching terminal item; excludes private routing/reasoning. Adds one model call per completed request. Version 6 deployed in isolated FEVM validation. |
| New guardrail policies and domain-only evaluation selection | Team `config.yaml` and `fixtures/adversarial_dataset.json` | PII input/output mask, jailbreak input block, unsafe input/output block; streaming output checks. Domain rubrics retained. Old correctness/relevance/safety built-in evaluation selections removed for this team only; framework support remains. PII fixtures expect masking instead of rejection. |
| Separate evidence retrieval from long synthesis | Team `configs/prompts.json`, `agent/workers/platform_engineering.py`, supervisor implementation | Worker instructed to return evidence and citations within 600 words. Final-answer length is the supervisor's responsibility. Prompt fingerprint refreshed. |
| Explicit supervisor generation budget | Team `config.yaml` and supervisor implementation | llm.max_tokens: 8192 is passed to ChatDatabricks. Remote worker remains at its existing 4096-token budget. Version 7 deployed and validated on the isolated FEVM endpoint. |

## Already in the customer baseline; no new rewrite needed here

- Genie uses the conversations SDK and the provided Genie space ID.
- Genie caller credentials use ModelServingUserCredentials / OBO; no silent system-identity fallback.
- Registration auth_policy / user_api_scopes support.
- Existing ResponsesAgent / Chat Completions target adapters and team inference/fixture precedence.
- Shared registration/deployment pipeline, target loading and package/asset handling.

Keep customer hosts, resource names, Genie space, SQL warehouse permissions,
auth_policy and credential configuration appropriate to that workspace. Do not
copy FEVM-specific names, credentials, experiment IDs, bundle state or diagnostic
scripts as production requirements.

## Migration and validation checklist

- [x] Config-driven input/output guardrails, rank ordering, custom judge prompts and decision metadata.
- [x] Deterministic sensitive-data masking (default) or blocking, including progressive masking.
- [x] Team final-answer streaming, concise worker evidence and supervisor 8192-token budget.
- [x] Scoped iterator cleanup and demand-driven bridges without global MLflow patches.
- [x] Supervisor stream usage and databricks-langchain 0.8.0 cumulative-usage normalization.
- [x] Separate agent/guardrail usage and estimated costs; missing local model-call detection.
- [x] Previous-plus-current output judge blocks; supervisor threshold 1024 characters, shared default 256.
- [x] Local integration regression: 324 passed.
- [x] FEVM regression `85842122491322`: 323 integration and 131 unit tests passed before the additional wrapped cancellation case.
- [x] Historical version-7 pipeline `605434830184749` and all six direct endpoint checks passed; this does not validate version 8.
- [ ] Final FEVM regression `184285188129475`: result not verified in this commit.
- [ ] Version-8 pipeline `568144470597692`: registration and pre-deployment evaluation succeeded; deployment and endpoint checks remain unverified in this commit.
- [ ] Actual HTTP-disconnect cleanup and native streamed-span/token comparison: pending deployed-endpoint verification.

Natural final-item completion evaluates and flushes the remainder. A **500 ms
pause flush is not implemented**. Raw EOF without a terminal item fails closed.
Already delivered text cannot be retracted. Arbitrary synchronous code already
blocked inside next() needs provider timeouts or cooperative cancellation.
Two-block judge context cannot detect intent requiring distant earlier blocks.

Usage covers observed_local_model_calls, not end-to-end billed usage: remote worker
internals and Genie costs need separate reporting. Costs are configured-rate estimates.
FEVM harnesses and historical diagnostic probes are not runtime dependencies.
Endpoint API checks do not establish App/UI behavior.

## Example team configuration after the shared framework update

```yaml
llm:
  endpoint: <customer-supervisor-serving-endpoint>
  api: model_serving
  max_tokens: 8192

guardrails:
  enabled: true
  stream_chunk_chars: 1024
  policies:
    - name: sensitive_data
      type: pii
      rank: 1
      phases: [input, output]
      action: mask
      response_evaluation: streaming
    - name: jailbreak
      type: jailbreak
      rank: 2
      phases: [input]
      conversation_window: 2
      model: <customer-judge-serving-endpoint>
    - name: unsafe
      type: unsafe
      rank: 3
      phases: [input, output]
      model: <customer-judge-serving-endpoint>
      action: block
      response_evaluation: streaming
```

The conversation window above is illustrative; choose a value appropriate for the
customer. Existing supervisor config still uses the default one-turn window.
Setting llm.max_tokens alone has an effect only when the team model constructor
reads and passes it to its model client; that team change is included here.
For full-response evaluation, choose response_evaluation: full instead.
Ranks 1/2/3 are equivalent in ordering to the FEVM team's 10/20/30.

Suggested order: update the shared runtime and evaluation files together, migrate
team policies and fixtures, apply the team streaming/prompt/budget changes, then
register/evaluate/deploy through the existing customer pipeline. Validate normal
and blocked inputs, PII across stream boundaries, long platform answers and
cost-only routing. Treat cancellation and full streaming usage accounting as
open deployed-endpoint gates until the pending transport and usage checks pass.

Consumers of old trace tags also need review: new policies use
agentops.guardrail.input.* and agentops.guardrail.output.* instead of the old
pre_llm/post_llm phase labels. Read detailed decisions from
custom_outputs.guardrails.evaluations. Each policy record identifies name, type,
phase, action, status, flagged and blocked, with reason/confidence/classifications
or masking fields where applicable. A flagged PII mask decision is not a block.


## Current streaming fixes under validation

See [stream lifecycle validation](stream-lifecycle-validation.md) for the new
scoped iterator-close boundary, demand-driven bridges, provider-0.8.0 usage
normalization, missing-call detection, and separate agent/guardrail usage tags.
The supervisor enables `stream_usage=True`. Iterator-level regression checks pass; deployed transport and final endpoint
verification remain open as listed above.
Streaming output LLM checks now use the previous and current block rather than
the full cumulative answer, as requested. Input/full-response checks are unchanged.
