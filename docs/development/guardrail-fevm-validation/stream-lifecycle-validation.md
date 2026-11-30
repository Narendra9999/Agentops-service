# Streaming cleanup and usage validation

Branch: `feat/platform-intelligence-supervisor`. Isolated serving endpoint:
`fe-platform-guardrails-validation`. The original supervisor endpoint is unchanged.

## Changes under validation

- `inference/stream_tracing.py`: explicitly close the owned synchronous iterator and end its span on completion, failure, or consumer cancellation. Remove only MLflow's tracing/validation decorator layers at this boundary, preserving team decorators. Keep active spans scoped to generator execution, with the current parent trace. No global MLflow monkey patch.
- `inference/async_runtime.py`: apply the scoped stream owner to AgentOPS serving classes. Both sync/async stream bridges advance only on consumer demand, avoiding prefetch into a blocking `next()` after the consumer has stopped.
- `inference/agent_middleware.py`: adapt ordinary MLflow-decorated team streams through the same closing boundary without requiring team inheritance or instrumentation.
- `observability/provider_stream_usage.py` and `observability/tracing.py`: version-scoped compatibility for databricks-langchain 0.8.0's duplicated cumulative streaming usage. Normalize metadata before native MLflow callbacks and AgentOPS accounting, preserving content and tool chunks. Other provider versions are unchanged.
- `observability/usage_tracking.py`: deduplicate completed model runs; report missing local model usage as partial; split recorded agent and guardrail usage without adding either twice to totals.
- Team supervisor: enable `ChatDatabricks(stream_usage=True)`.
- Streaming output judge: evaluate only the previous approved block and the current pending block. The supervisor uses `stream_chunk_chars: 1024`; the shared default remains 256. Input conversation windows and full-response evaluation are unchanged. PII masking still scans the raw prefix and retains its separate identifier tail.

The two-block judge deliberately does not reconsider older blocks. It detects
violations within the current window, including boundaries between adjacent
blocks; it cannot guarantee detection of intent assembled across distant blocks.
The cost of LLM text evaluation grows approximately linearly with answer length,
plus a fixed prompt per check. Deterministic PII scanning is separate.

## Added response/trace tags

Existing `agentops.tokens.prompt/completion/total`, `agentops.llm_requests`, and
`agentops.cost_usd` remain aggregates of observed local calls. Their breakdowns:

- `agentops.tokens.agent.prompt/completion/total`
- `agentops.tokens.guardrail.prompt/completion/total`
- `agentops.llm_requests.agent` / `.guardrail`
- `agentops.cost.agent_usd` / `.guardrail_usd`
- `agentops.usage.missing_local_model_calls`
- `agentops.usage.status`: complete or partial for the reported scope

Costs are configured-rate estimates. Remote worker internals and Genie service
costs are not made visible by enabling supervisor stream usage. The scope remains
`observed_local_model_calls`; these are not end-to-end billed totals.

## Evidence so far

- Initial FEVM cleanup validation: run `123417240514371`, 318 integration and 131 unit tests passed, including both previously failing cancellation cases.
- Raw provider probe: one call reported 13 input + 17 output = 30 total tokens, while uncorrected databricks-langchain emitted that usage twice. With compatibility enabled, its emitted usage summed to exactly 30.
- Latest local integration suite with the two-block change: 324 passed.
- Final FEVM regression run: `184285188129475`: SUCCESS. Corrected earlier run `85842122491322` passed 323 integration and 131 unit tests.
- AgentOPS rollout run: `568144470597692`: SUCCESS, all six stages. Version 8 READY/NOT_UPDATING with 100% traffic; all six direct endpoint cases passed.
- Superseded rollout `377380438852492` was cancelled before deployment after the requested switch from cumulative checks to two-block checks.

## Cancellation boundaries

Closing a stream unwinds the owned async task and resource scope, ends its span,
and avoids persisting an incomplete assistant answer. Python cannot forcibly
interrupt arbitrary synchronous customer code already blocked inside `next()`;
that operation still needs a provider timeout or a cooperative cancellation API.
Consumer-demand bridges prevent avoidable prefetch, not that language limitation.
A transport disconnect can only stop execution once the serving transport signals
cancellation/closes its iterator. HTTP-disconnect validation remains a separate
check from deterministic iterator-close tests.

Natural final-item completion evaluates and flushes the remainder. No 500 ms pause
flush is implemented. Raw EOF without a terminal item fails closed.

## Independent native-span reconciliation (2026-11-30)

Both completed progressive streams passed. Read native `mlflow.chat.tokenUsage`
on LLM/CHAT_MODEL spans, categorize `guardrail_judge_model` separately, and
compare input/output/total tokens plus call counts against response tags.
No parent AGENT aggregates or remote-worker internals are included.

| Trace | Agent tokens (3 calls) | Guardrail tokens | Aggregate tokens |
|---|---:|---:|---:|
| `tr-482aa3baaba8c7c6f89af17c13dd7357` | 11,734 | 9,183 (11 calls) | 20,917 |
| `tr-d305c46ff16f534c588dfacf3ead7c73` | 13,763 | 11,083 (13 calls) | 24,846 |

All supervisor spans contained usage. Input/output totals and request counts
matched exactly, not just aggregate arithmetic. Output judge evaluation windows
remained approximately 1–2.1K characters. This validates observed local token
accounting, not billed costs, remote worker totals, HTTP disconnect behavior or
the subsequently added custom approval policy.

[Machine-readable evidence](stream-lifecycle/native-span-reconciliation.json).
Reproduce with `tests/fevm/native_span_reconciliation.py`, an explicitly selected
profile, saved endpoint case results, and an output path. Trace retention and
workspace permissions affect availability.
