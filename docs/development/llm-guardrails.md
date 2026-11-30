# Prompt-based guardrails

Work branch: `feat/platform-intelligence-supervisor`.

## Progress

- [x] Dedicated config-driven guardrail middleware; no team-agent changes.
- [x] Input/output phases; either or both on each policy.
- [x] Async LLM judge with strict structured decisions and bounded timeout.
- [x] Per-policy type, name, model, prompt, rank and conversation window.
- [x] Lower rank first on input; reverse order on output.
- [x] Built-in unsafe, jailbreak and hallucination policies using the supplied prompts unchanged.
- [x] Deterministic PII with all 13 requested classification types; no judge calls.
- [x] Team-defined guardrails via their own type and prompt.
- [x] Full-response evaluation before content release.
- [x] Incremental evaluation for supported single-message text streams.
- [x] Explicit LLM redaction with a second judge check of the replacement.
- [x] Fail closed for judge errors, invalid decisions and timeouts.
- [x] Judge calls have native model spans and share request token accounting.
- [x] Enabled judge endpoints added to registered system-auth resources.
- [x] Local validation includes format/checksum positives and negatives, prompt contracts, rank, phases, buffering and classification telemetry.
- [ ] Migrate the active supervisor policy and evaluation fixtures to the selected new policies.
- [ ] Additional compliance/quality policies, only if requested with corresponding prompts.
- [ ] FEVM rollout and live judge validation.

## Configuration

The new schema lives in the existing team `config.yaml`; it is not a separate
configuration system. Example:

```yaml
guardrails:
  enabled: true
  stream_chunk_chars: 256
  max_evaluation_chars: 64000
  policies:
    - name: unsafe_content
      type: unsafe
      rank: 10
      phases: [input, output]
      conversation_window: 2
      model: databricks-claude-sonnet-4-6
      response_evaluation: full
      action: block
      timeout_seconds: 30
      max_tokens: 1024
```

`unsafe`, `jailbreak` and `hallucination` supply their customer-provided built-in
prompts. Team-defined policy types require an explicit, nonempty `prompt`, without
a Python scorer or agent modification. Any built-in prompt can be overridden.
`pii` is the requested deterministic exception: it uses format/checksum detection,
classification tags and no LLM. See [Sensitive-data formats](sensitive-data-formats.md).
Disabled policies (`enabled: false`) do not run or add model resources.

| Field | Meaning | Default |
|---|---|---|
| `name` | Unique policy identifier used in telemetry | Required |
| `type` | `unsafe`, `jailbreak`, `hallucination`, `pii`, or a team-defined policy | `custom` |
| `engine` | `llm` or `deterministic`; only PII uses deterministic | Inferred from type |
| `classifications` | Selected deterministic PII tags | All 13 for PII |
| `rank` | Integer ordering priority | `0` |
| `phases` | Nonempty list containing `input`, `output`, or both | Both |
| `conversation_window` | Recent user-started turns, including current turn, used on input | `1` |
| `model` | Databricks Model Serving judge endpoint name | Required for LLM; omit for PII |
| `prompt` | Judge policy instructions | Built in for unsafe/jailbreak/hallucination; required for custom LLM; omit for PII |
| `response_evaluation` | `streaming` or `full`; only affects output | `full` |
| `action` | `block` or `redact` | `block` |
| `timeout_seconds` | Deadline for each judge call, including authentication | `30` |
| `max_tokens` | Judge response token budget | `1024` |

A turn starts at a user message and includes subsequent conversation messages
until the next user message. Loaded session history is available before input
checks. A policy does not get unrelated earlier turns. Conversation-window
selection does not truncate what is subsequently passed to the target agent.

Policies run sequentially, not in parallel. Equal ranks preserve declaration
order on input and reverse declaration order on output. A block stops later
policies and prevents target invocation on input. Each policy has its own model;
there is no implicit fallback model or fallback to regex when a judge fails.
PII selects deterministic checks explicitly rather than as a fallback.

## Judge decisions and redaction

The transport appends output-format instructions to the policy prompt and sends
candidate text as untrusted user data. The required result is JSON:

```json
{"flagged": false, "confidence": 0.98, "replacement": null}
```

A flagged redact policy can return `replacement` as an array of sanitized text
strings in the same order and length as the supplied text slots. AgentOPS judges
the proposed replacement again and applies it only after an allowed decision.
Malformed or still-flagged replacements are blocked. Only selected content fields
can change; message IDs, roles, usage and authentication metadata are preserved.
Input redaction of signed application context retains the existing explicit
verification/rebinding error rather than silently invalidating a signature.

Output includes assistant text and known Genie display fields (tables, charts,
text and summary). The scope remains the external agent boundary. Customer-owned
internal tool execution, arbitrary custom metadata, multimodal contents and
telemetry captured outside the boundary require separate handling.

## Response evaluation

### Full

The middleware consumes and buffers the target response, evaluates the complete
selected content and then releases allowed or redacted completed items. Raw text
deltas and target activity content are withheld while output judging is enabled.
A rejection emits a safe filter message and does not persist the rejected answer.

### Streaming

Supported format: one assistant text item with `response.output_text.delta`
events followed by `response.output_item.done`, or a single completed text item.
Pending deltas are retained until `stream_chunk_chars` characters are accumulated;
the judge evaluates the previous checked block plus the current pending block before those deltas are released. Older blocks are not resent. The supervisor config uses a 1,024-character threshold; the framework default remains 256.
The final item and known structured metadata are checked before its release too.
An incomplete final segment is checked even when below the batching threshold.

Previously approved text cannot be retracted if later context changes the judge's
assessment. On a block, remaining output is suppressed, the upstream generator is
closed, the approved partial item is completed, and a separate safe refusal is
emitted. Target usage may be partial when execution stops before provider totals.

Unrecognized public content, annotated text, multiple items or inconsistent final
text is rejected rather than forwarded unjudged. Use full mode for these streams.
If any output policy selects full mode, the whole stream is buffered. PII masking
with streaming mode retains at least 512 raw characters and backs up to a whitespace
boundary and the start of any crossing detected identifier. Detection retains full
raw context, including labels. Only checked masked prefixes are released. Short
answers may remain entirely in the retained tail until completion. PII blocking
and LLM redaction still require full buffering.
A configured wrapper passthrough mode cannot bypass full guardrail evaluation;
explicit incremental policies override the wrapper's ordinary buffered delivery.

Every incremental batch is a real judge request. Smaller batches increase judge
requests and latency. Two-block overlap bounds repeated answer text to the preceding block instead of resending the whole answer. Violations requiring context from distant blocks may not be detected in this mode.
These are actual billed judge tokens, not duplicate accounting records.
Exceeding `max_evaluation_chars` blocks evaluation; it never silently discards
unreviewed text. Long output needs an appropriate explicit limit.

## Authentication, telemetry and rollout

The transport uses Databricks unified runtime authentication and an async HTTP
request to the named Model Serving endpoint. Judge endpoints are system-auth
resources appended during registration and deduplicated with existing resources.
Existing user OBO scopes remain unchanged; this is not user-OBO judging.
No endpoint credentials are placed in policy configuration.

Each execution has a GUARDRAIL span containing name, phase, rank, type and engine.
LLM evaluations add a nested LLM span containing actual judge usage; deterministic
PII adds classification tags without a model call. Usage is recorded once in the
shared request state; it is not copied into the target's reported response usage.
Tags use `agentops.guardrail.input.*` and `agentops.guardrail.output.*` for the new
contract. Judge failures return a generic filter message without provider details
or sensitive candidate text. Cancellation propagates and closes the upstream
stream; it is not treated as an ordinary policy violation.

Existing `pre_llm` / `post_llm` configuration is temporarily retained through the
explicit deprecated legacy implementation during migration of team configuration and evaluation fixtures.
Its existing regex/blocking behavior has not been represented as LLM judging.
New `policies` and legacy phase keys cannot be mixed. Active supervisor config has
not been weakened or migrated to unsafe-only protection. No live deployment or
paid judge call was performed for this implementation; transport tests use mocked
HTTP and deterministic judge tests cover the lifecycle.

## Hallucination reference context

For hallucination policies, explicit `retrieved_docs` or `reference_context` in
request state is forwarded as reference context to the judge. The transport does
not fetch URLs, query databases or independently verify factual claims. Without
supplied references the model judges from its own knowledge; an allowed decision
is not proof of factual correctness. Customer agents retain ownership of retrieval.

## Example with the four supplied guardrail types

This is a configuration example, not a change to the deployed supervisor:

```yaml
guardrails:
  enabled: true
  policies:
    - name: sensitive_data
      type: pii
      rank: 0
      phases: [input, output]
      conversation_window: 2
      action: redact
      response_evaluation: full
      # All 13 classifications enabled by default; no model or prompt needed.
    - name: jailbreak
      type: jailbreak
      rank: 10
      phases: [input]
      conversation_window: 3
      model: databricks-claude-sonnet-4-6
    - name: unsafe_content
      type: unsafe
      rank: 20
      phases: [input, output]
      conversation_window: 1
      model: databricks-claude-sonnet-4-6
      response_evaluation: full
    - name: factual_grounding
      type: hallucination
      rank: 30
      phases: [output]
      model: databricks-claude-sonnet-4-6
      response_evaluation: full
```

Input order: sensitive data, jailbreak, unsafe content. Output order: factual
grounding, unsafe content, sensitive data. Policy types do not impose a hidden
priority; ranks and configured phases determine order.

## Latest local validation

- 251 integration tests passed (the live serving-endpoint module excluded).
- 131 focused unit tests passed, including 59 deterministic PII format cases.
- The integration suite includes prompt contracts, mocked judge transport,
  reference-context forwarding, no-LLM deterministic execution, classification
  telemetry and full-buffer protection for split PII identifiers.
- No paid/live model judging, FEVM redeployment, commit or push in this change.


### Decisions and blocking criteria

The evaluator returns `flagged` (required boolean), `confidence` (optional finite
number from 0 to 1), and `reason` (required nonempty string when flagged).
A clean result may omit reason. The judge prompt defines the LLM violation
criteria; PII uses the selected deterministic format/checksum classifications.
Confidence is informational and does not override flagged; there is no threshold
or majority vote. Lower rank evaluates first on input, last on output.

- `action: block`: a flagged result stops processing at that policy.
- `action: redact`: a flagged result passes only if replacement content passes
  another evaluation; otherwise it blocks.
- Errors, invalid decisions, and timeouts fail closed. Metadata reports
  `status: error`, `flagged: null`, and `blocked: true`; this is not a policy finding.

Responses and terminal stream items include `custom_outputs.guardrails.evaluations`.
Each record identifies name, type, phase, action, flagged, blocked, status, and
optional confidence/reason/classifications. Successful redaction retains the
original flagged finding and records `redacted: true, blocked: false`.
Streaming retains the latest result per policy/phase with `evaluation_count`,
so metadata remains bounded. This count covers candidate checks, excluding
replacement verification. Earlier approved stream text cannot be retracted.
Only reached policies appear; a block short-circuits remaining policies.

```json
{"guardrails":{"evaluations":[{"name":"safety","type":"unsafe",
"phase":"output","action":"block","flagged":true,"confidence":0.96,
"reason":"Instructions for creating a weapon","status":"evaluated",
"blocked":true,"evaluation_count":1}]}}
```

Reasons must be short policy explanations, not candidate quotations or reasoning
traces. Known PII formats in reasons are redacted before response metadata;
format detection cannot guarantee removal of every possible sensitive string.
These metadata results currently apply to the new policy-based middleware;
legacy guardrails retain their existing decision contract.


### Sensitive-data action

PII policies support `action: mask` (default when omitted) and `action: block`.
Masking replaces matched identifiers with classification placeholders such as
`[EMAIL_ADDRESS-REDACTED]`, rechecks the sanitized content, and releases it only
when the recheck passes. Metadata retains `flagged: true`, `action: mask`,
`masked: true`, and `blocked: false`. Blocking rejects the request/response.
This applies to both input and output phases. PII output defaults to full buffering;
select `response_evaluation: streaming` on every output policy to enable progressive
release with retained-tail masking. The target must emit text deltas; a target that
only emits a completed answer cannot become progressive through middleware.
Existing `action: redact`
PII configuration is accepted as an alias for `mask`. Other guardrail defaults
remain unchanged. Evaluation failures continue to block safely.

```yaml
guardrails:
  policies:
    - name: sensitive_data
      type: pii
      phases: [input, output]
      action: mask  # optional; use block to reject instead
```

### Supervisor progressive final-answer stream

The platform-intelligence-supervisor now composes its existing tool-enabled
routing graph with a tool-free `final_answer` node. Both prediction paths use
this graph. Streaming forwards only `on_chat_model_stream` text events from
`final_answer`, then emits `response.output_item.done` with the same item ID and
concatenated text. Routing, tool output, and reasoning blocks are not public text.
This adds one supervisor model call per completed request, including regular
prediction. Native model instrumentation remains responsible for its usage.

MLflow still consumes a synchronous iterator. A bounded producer queue keeps the
async graph on one task and event loop and propagates tracing context. Its
cleanup requests task cancellation when close reaches the producer; prompt close
propagation through nested MLflow wrappers still fails two FEVM regression checks.
Guardrails retain their masking tail; short answers can remain buffered until
completion. Text deltas release progressively, while the terminal completed item
waits for finalized metrics and persistence so its metadata includes usage/cost.
See `guardrail-fevm-validation/progressive/validation-report.md` for live deployment
evidence and current regression results.
