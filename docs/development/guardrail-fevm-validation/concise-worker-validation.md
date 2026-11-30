# Concise platform evidence and supervisor output budget

Source branch: feat/platform-intelligence-supervisor.
Endpoint: fe-platform-guardrails-validation (isolated validation endpoint).
Registered model: fevm_catalog_naren.agentops_multi.platform_guardrail_validation, version 7.
Pipeline: https://fevm-classic-stable-naren.cloud.databricks.com/jobs/363903087267242/runs/605434830184749?o=7474644082064164

## Changes

- Team config sets llm.max_tokens: 8192; team ChatDatabricks constructor passes it explicitly.
- Supervisor prompt delegates source-backed evidence gathering rather than long-form writing.
- Platform connector asks for a brief of at most 600 words with citations, preserving the task's topics and facts. This is an instruction, not mechanical truncation.
- The supervisor remains responsible for the user's final-answer length requirement.
- Existing remote worker keeps its 4096-token generation budget.
- No automatic generation retry or acceptance of truncated output was added.
- Prompt fingerprint was recalculated; existing OBO, Genie conversations and framework policies are preserved.

## Validation

- [x] Supervisor integration tests: 16 passed.
- [x] Full local integration suite: 315 passed.
- [x] Strict bundle validation and runtime source staging checks passed.
- [x] Version 7 registered and deployed; READY, NOT_UPDATING, 100% validation traffic.
- [x] Pre-deployment quality gate: cost rubric 5/5, platform rubric 5/5, guardrail accuracy 1.0.
- [x] Direct normal platform request passed.
- [x] Direct normal cost request passed.
- [x] Both long-answer streaming requests passed: 1,462 words / 44 deltas (42.191 s first delta, 84.999 s completion) and 1,313 words / 41 deltas (41.13 s first delta, 78.211 s completion). No HTTP 400; emitted deltas match final text; PII masked; completion metadata present.
- [x] Traces confirm exactly one successful platform-worker call per long request: 559-word and 529-word evidence briefs.
- [x] Cost-only trace calls cost_intelligence without platform_engineering.
- [x] Direct jailbreak/unsafe blocking passed; all six direct endpoint cases passed.
- [x] Pipeline smoke passed.
- [x] Post-deployment gate passed: {"passed": true, "quality_passed": true, "quality_scores": {"cost_estimation_quality/mean": 4.333333333333333, "platform_evidence/mean": 4.666666666666667}, "guardrail_accuracy": 1.0, "evaluation_id": "a46cee0c-63a0-43e3-a186-ba16317c0eb5"}.
- [x] All six original AgentOPS pipeline stages completed successfully.

This change addresses the worker generation-length failures. The two known
synchronous cancellation failures and missing native token usage on supervisor
stream spans are separate open issues; this rollout does not claim to fix them.
Original supervisor endpoint and custom App are not changed. Changes remain uncommitted.
