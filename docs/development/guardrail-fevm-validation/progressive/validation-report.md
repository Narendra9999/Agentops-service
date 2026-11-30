# Progressive streaming and guardrails — FEVM validation

Endpoint: `fe-platform-guardrails-validation` (isolated validation endpoint).
Source branch: `feat/platform-intelligence-supervisor`.
CLI profile: `fevm-naren`.
Final model: `fevm_catalog_naren.agentops_multi.platform_guardrail_validation`, version **6**.
Pipeline: [779081389260031](https://fevm-classic-stable-naren.cloud.databricks.com/jobs/363903087267242/runs/779081389260031?o=7474644082064164).

## Validation checklist

- [x] Strict bundle validation; staged runtime source hashes match the working branch.
- [x] Local integration regressions: **315 passed** (live-endpoint module replaced by direct endpoint checks).
- [x] Selected local unit regressions: **131 passed**.
- [x] FEVM selected unit regressions: **131 passed**.
- [x] FEVM live policy cases: **15/15 passed** on the final revision.
- [x] PII input/output default mask, explicit mask and block (live).
- [x] Unsafe allow/block, jailbreak blocking, hallucination with supplied reference evidence (live).
- [x] Full and incremental LLM response checks (live).
- [x] Progressive masking with real unsafe-content judge and split-email chunks (live).
- [x] Overlapping IBAN/card spans retained and masked as a union (live).
- [x] All 13 PII classifications across character-sized chunks (FEVM integration suite).
- [x] Rank order, input/output selection, custom prompt validation, judge fail-closed handling and response metadata (FEVM integration suite).
- [x] Supervisor exposes only final-answer-node text; ignores routing, worker and reasoning output (local/FEVM tests).
- [x] Claude-compatible final stage ends its request with a user message (live registration/prediction).
- [x] Completion is deferred until framework metrics and persistence finish; text deltas remain progressive (local/FEVM regression test).
- [x] Final pre-deployment gate passed: guardrail accuracy **1.0**; cost rubric **4.333/5**, platform rubric **5/5**.
- [x] Version 6 READY, NOT_UPDATING, 100% traffic on the isolated validation endpoint.
- [x] Pipeline successful; smoke passed; post-deployment evaluation passed on retry (guardrail accuracy 1.0, cost rubric 4/5, platform rubric 4.333/5).
- [x] Normal platform and cost requests plus jailbreak/unsafe blocks passed direct endpoint validation.
- [x] Native platform trace: 8,474 total tokens matches payload tags; five guardrail spans; estimated cost $0.048258.
- [ ] Long progressive streaming check failed twice with HTTP 400 originating from the remote platform worker endpoint fe-platform-single-validation, before final-answer streaming. Its error response has not yet been diagnosed. Version 6 streamed completion metadata therefore remains unverified end to end.
- [ ] Full FEVM integration suite: **313 passed, 2 failed** — see open issues.

## Open issues

Two synchronous stream-close cleanup checks fail on FEVM Python 3.12 / MLflow 3.11.1:

1. `test_stream_close_cleans_native_resources_without_saving_partial_answer[True]` — previously reproduced on the committed baseline.
2. `test_supervisor_stream_releases_only_final_node_and_closes_on_cancel` — the public final-only text assertion passes, but closing the MLflow-wrapped supervisor iterator does not promptly set the cleanup event.

These failures are retained, not skipped or marked as passes. The second is
consistent with the nested MLflow generator-close behavior but has not been
independently proven to have the same root cause. Prompt cancellation/cleanup
through the deployed wrapper is therefore not validated.

Final regression artifact run: `b2f614275f214ec3926d7c42f0ef65b1`.
Final live-policy run: `513902197442251`.

## Behavior and scope

Routing completes before the tool-free final-answer node starts. Only this node's
text deltas are forwarded. This adds one model call per completed request.
The middleware evaluates cumulative text at the configured 256-character threshold
and retains at least 512 raw characters for PII masking. Short answers may remain
buffered until completion. Each LLM incremental evaluation is a paid judge call;
these are separate calls, not duplicate usage accounting.

Hallucination remains disabled in the supervisor configuration until reference
context is supplied. Its implementation was tested using explicit synthetic evidence.
Native/AgentOPS usage tags describe observed local calls; they do not claim to
include every remote worker's internal model usage. Costs are configured-rate estimates.
The custom App and the original supervisor endpoint are outside this isolated rollout.

## Corrections found during validation

- Claude rejected assistant-message prefill in the new final-answer stage; an explicit final user instruction fixes its request contract.
- Overlapping IBAN/card detections required moving the retained boundary backwards across the full overlap union.
- Version 5 proved progressive delivery (57 deltas, first at 49.936 s, completion at 108.438 s), but its terminal event lacked finalized usage/cost tags. Version 6 defers only completion until metrics are finalized. Version-5 results are retained separately; they are not treated as a full pass.

See the adjacent JSON files for registration, pre/post evaluation, live policy,
regression, endpoint and native trace evidence as each completes.

## Follow-up investigation

The worker traces `tr-f76c912be47c0e70155a79afd94f8f00` and
`tr-28fb79e2bfa09c741f74421c589092d0` both report
`Chat Completions target did not complete successfully: length`.
The deployed platform worker has a 4,096-token generation budget. An exact
request replay succeeded, confirming that the request is valid but completion
length varies. Truncated output is still rejected rather than presented as complete.

A separate version-6 streaming request without workers passed: 35 public deltas,
first at 35.801 seconds, completion at 71.98 seconds, 9,622 final characters.
Deltas exactly match the completed answer; input email is masked; final payload
contains usage, estimated cost and latency tags. This validates the version-6
completion-metadata fix independently of the worker failure.

Focused cleanup diagnostics on FEVM Python 3.12.3 / MLflow 3.11.1 reproduced both
synchronous failures with inherited tracing, valid experiment ID and tracing
disabled. The async-only case passes in all three comparisons. Local Python
3.12.16 passes all 315 integration tests. The failure is therefore not explained
by a missing experiment or by a generic Python-3.12 incompatibility.
The explicit-close diagnostic passed all three selected cases on FEVM (both
synchronous failures plus the async control): 3 passed in 0.81 seconds. It adds
`generator.close()` / `await generator.aclose()` in a `finally` around MLflow's
stream iteration, only within the diagnostic subprocess. This confirms missing
close propagation in the MLflow generator wrapper is causal. No production
compatibility patch or project dependency upgrade has been applied. MLflow
3.12.0 was inspected in an isolated local environment and still has the same
missing-finally structure; changing that dependency alone is not a demonstrated fix.

Diagnostic run: `439736883523856`, task `105724610641351`.

The independent stream's native trace matches the delivered usage values, but
its two ChatDatabricks stream spans have no native token usage. The recorded
58,828 tokens cover observed judge calls, not a validated complete supervisor
model total. Metadata delivery and completeness of streaming usage accounting
are separate checks; the latter needs follow-up.


Subsequent concise-worker and explicit supervisor-budget rollout: version 7 passed
all six pipeline stages and all six direct endpoint checks, including two long
platform-answer streams. See ../concise-worker-validation.md for current evidence.
