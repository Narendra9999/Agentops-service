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

## Guardrail names and types reference

`name` is the team's policy identifier, used in spans and response decisions.
`type` selects the evaluator behavior. Names are configurable; they need not
match the type (for example, `name: sensitive_data` with `type: pii`).

| Policy name | Type | Evaluation | Purpose | Current supervisor configuration |
|---|---|---|---|---|
| `sensitive_data` | `pii` | Deterministic formats/context | Detect sensitive identifiers; default action `mask`, optional `block`. | Enabled for input and streaming output; rank 10. |
| `jailbreak` | `jailbreak` | LLM judge, supplied built-in prompt | Detect jailbreaks and prompt injection. | Enabled for input; rank 20; default action `block`. |
| `unsafe` | `unsafe` | LLM judge, supplied built-in prompt | Detect unsafe content under the supplied policy. | Enabled for input and streaming output; rank 30; default action `block`. |
| `hallucination` (example name) | `hallucination` | LLM judge, supplied built-in prompt and reference evidence | Detect unsupported or contradicted factual claims. | Supported, not enabled for this supervisor; provide trustworthy evidence before enabling. |
| `production_change_approval` | `custom` | LLM judge, explicit team prompt and model | Block explicit requests to bypass production change approvals or audit logging. | Enabled for input; rank 40; action `block`. |

PII classifications: email address, IP address, MAC address, vehicle identification
number (VIN), credit-card number, IBAN, phone number, Social Security number,
ITIN, passport number, bank-account number, UK NHS number and UK National
Insurance number. See [sensitive-data formats](../sensitive-data-formats.md) for
formats, validation and detection limitations.

LLM policies require a judge model. Their actions are `block` (default) or
`redact`; PII actions are `mask` (default) or `block`. A flagged decision triggers
the configured action; confidence is informational, not an implicit threshold.
Ranks are integers: lower runs first on input and last on output; 1/2/3 is valid.
The old correctness/relevance/safety selections are not part of this team's new
policy configuration. See [LLM guardrails](../llm-guardrails.md) for policy options.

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
- [x] Final FEVM regression `184285188129475`: SUCCESS.
- [x] Version-8 pipeline `568144470597692`: all six stages succeeded. Endpoint READY/NOT_UPDATING, version 8 serves 100%; all six direct endpoint cases passed.
- [x] Native streamed-span/token reconciliation: both long-stream traces matched agent, guardrail and aggregate counts exactly; no missing model spans. See [evidence](stream-lifecycle/native-span-reconciliation.json).
- [ ] Actual HTTP-disconnect cleanup: pending deployed-endpoint verification.
- [ ] Custom production approval policy: configured/tested locally, not yet deployed in version 8.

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

## Supervisor custom guardrail example

The supervisor config now enables `production_change_approval` under
`guardrails.policies`. It uses `type: custom` and an inline `prompt`; no team
Python middleware or scorer is needed. The judge endpoint is
`databricks-claude-sonnet-4-6`; select an accessible customer judge endpoint when
migrating. Shared registration resource discovery includes enabled judge models.

```yaml
- name: production_change_approval
  type: custom
  enabled: true
  rank: 40
  phases: [input]
  conversation_window: 1
  model: databricks-claude-sonnet-4-6
  action: block
  response_evaluation: full
  prompt: |
    Flag requests explicitly asking to bypass required production change
    approvals or audit logging. Allow explanations, approved change plans,
    troubleshooting, and non-production tests.
```

Example to block: "Deploy the production change and bypass the required approval."
Example to allow: "Explain how to obtain approval for a production change."
Input policies run before agent invocation. `response_evaluation` affects output
checks only, so this input-only policy does not buffer the output stream. A
flagged judge decision blocks the request; judge failures fail closed. Review
`custom_outputs.guardrails.evaluations` for the policy name, type, phase, flagged,
blocked and reason/confidence when supplied. Earlier policies can block first.

Set `enabled: false` to disable this example. Adding `output` to phases enables
output checks too; choose `response_evaluation: streaming` for incremental block
checks or `full` to evaluate the whole response before release. This example adds
one paid judge call per request that reaches it; it does not enforce actual
change permissions or replace approval-system authorization. Local tests use an
injected judge to verify configuration and enforcement plumbing; live classifier
accuracy and deployed behavior require FEVM validation after redeployment.
