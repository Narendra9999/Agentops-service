# FEVM guardrail validation

This rollout uses an isolated copy of the existing platform-intelligence-supervisor
team and the unchanged six-stage AgentOPS pipeline. The endpoint is
`fe-platform-guardrails-validation`; the registered model name is
`fevm_catalog_naren.agentops_multi.platform_guardrail_validation`.
The existing supervisor endpoint retains its configuration during validation.

`config.yaml` captures the validation configuration. Sensitive-data policies omit
`action`, testing the new mask default. Unsafe and jailbreak use the supplied
built-in prompts through `databricks-claude-sonnet-4-6` Model Serving.
Hallucination is tested separately with explicit synthetic reference context;
it is not enabled on the supervisor without a reference-context integration.

The adversarial fixture reflects the selected policies: PII is masked instead of
blocked. Legacy length checks are not part of these new policies, so length-only
cases are excluded. The source team fixture now follows the same masking expectations.
Only the team custom rubrics remain enabled; built-in correctness, relevance, and
safety evaluation scorers have been removed from this team configuration.

Run `tests/fevm/guardrail_policy_validation.py` as a serverless notebook against
the staged source. It exercises input/output mask/block, default masking,
split-stream identifiers, and real judge decisions with the shared middleware.
The serving endpoint is additionally tested for platform and Genie routing,
regular and streamed masked responses, refusal, and returned evaluation metadata.

The first live policy run passed 10/13 checks. Three judges returned a Markdown
code fence around valid JSON. The parser now accepts exactly one fenced JSON
object while retaining strict decision fields and rejecting surrounding prose
and multiple objects. That initial pipeline run was canceled before deployment.


The optional `guardrail_regression_validation.py` notebook runs the existing
integration and unit suites in separate subprocesses on FEVM. It copies the
staged source to writable temporary storage, redirects bytecode caches, and
saves complete output as an MLflow artifact. When validating a staged policy
override, upload the original team config as
`tests/fevm/baseline_supervisor_config.yaml`; the regression harness restores it
only in its scratch copy. This keeps the older tests' configuration assumptions
separate from live validation of the new policy configuration.


The earlier build, before removing the built-in evaluation scorers, passed
pre-deployment evaluation: guardrail accuracy 1.0; correctness,
relevance, and safety each 1.0; cost-estimation quality 4.667/5; platform evidence
5/5. Evaluation ID: `4c05b555-6920-4581-bda1-c1d4d7e9cd1b`.


The revised configuration rollout is run `909445245341070` (job
`363903087267242`). Local integration regression: 280 passed. FEVM regression
previously passed 274/275 integration and 131/131 unit tests. The synchronous
stream-close cleanup timing test fails on both the candidate and committed
baseline under the FEVM runtime; the async variant passes. Baseline comparison
run: `758066910401752`. This remains a known baseline issue, not a clean
regression-suite pass.


Final revised rollout: all six pipeline stages succeeded. Endpoint
`fe-platform-guardrails-validation` is READY/NOT_UPDATING on model version 3.
Pre- and post-deployment guardrail accuracy: 1.0. Custom rubric means:
pre cost 4.667/5 and platform 5/5; post cost 5/5 and platform 4/5.
All five direct endpoint checks passed: platform answer, cost answer, input PII
masking, buffered Responses streaming with masking, and streamed jailbreak
refusal. The deployed full-response mode emits one output_item.done event;
incremental guardrail evaluation was validated separately by the live policy
notebook. Trace `tr-a3b11f406ed4f93c92babd8d6b66b827` is OK with 25 spans,
five GUARDRAIL spans, and 5,169 native tokens. Response tags include token
counts and configured-rate estimated cost. See endpoint-results.json.
