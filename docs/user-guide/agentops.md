# AgentOPS user manual

Reference branch: `feat/platform-intelligence-supervisor`. Updated 2026-11-30.
This guide describes the nonsplit `config.yaml` implementation. Team-specific
settings are distinguished from shared framework controls. An option in a team
agent is not automatically understood by every other agent.

## Contents

- [Architecture](#architecture)
- [Capabilities and ownership](#capabilities-and-ownership)
- [Request and response sequences](#request-and-response-sequences)
- [Team project structure](#team-project-structure)
- [Configuration reference](#configuration-reference)
- [Operating and validating an agent](#operating-and-validating-an-agent)

## Architecture

AgentOPS wraps an agent at model registration. It treats a single agent and a
supervisor as targets of the same middleware. Teams retain their orchestration,
model clients, tools and worker implementations. AgentOPS does not construct a
supervisor graph or require a particular orchestration library.

```mermaid
flowchart TB
  subgraph Build[Registration and deployment]
    C[Team YAML, agent code, prompts, scorers, fixtures] --> R[Shared RegisterModel]
    R --> M[MLflow model: CostTrackingResponsesModel]
    M --> E[Pre-deployment evaluation]
    E --> D[DeployAgent]
    D --> V[Smoke test and post-deployment evaluation]
  end
  subgraph Runtime[Serving runtime]
    U[App / Playground / API caller] --> S[Databricks Model Serving]
    S --> W[CostTrackingResponsesModel]
    W --> A[AgentOPSMiddleware and protocol adapter]
    A --> L[Shared request lifecycle]
    L --> G[Input and output guardrails]
    L --> H[Optional history and memory]
    L --> T[Team target agent]
    T --> P[Team models, tools and remote workers]
    L --> O[Tracing, usage, cost estimates and persistence]
    L --> OUT[ResponsesAgent response or stream events]
    OUT --> U
  end
  M -. packaged wrapper .-> W
  classDef framework fill:#dbeafe,stroke:#2563eb,color:#111827
  classDef team fill:#dcfce7,stroke:#16a34a,color:#111827
  classDef infra fill:#fef3c7,stroke:#d97706,color:#111827
  class R,M,A,W,L,G,H,O,E,D,V framework
  class C,T,P team
  class S,U,OUT infra
```

The MLflow entry point is `src/framework/inference/cost_tracking_model.py`.
Its `load_context()` resolves and constructs the team target, invokes the target's
optional loader, and creates `AgentOPSMiddleware(config, target)`. The middleware
uses the common lifecycle in `AgentOPSBase`; teams do not need to subclass it.
Agent instances/clients are reused; request state belongs to a new
`RequestContext`. There is no per-request agent cloning or `deepcopy(agent)`.

## Capabilities and ownership

| Capability | Shared AgentOPS responsibility | Team / platform responsibility |
|---|---|---|
| Target loading | Explicit module/class selection, conventional fallback, packaged imports | Implement the selected class; expose a constructible target and optional `load_context` |
| Protocol adaptation | Responses and Chat Completions targets; public serving contract is Responses | Return supported objects/chunks; keep internal orchestration private unless deliberately streamed |
| Async middleware | Async lifecycle, sync/async bridges and request resources | Async tools/providers where possible; timeouts for blocking operations |
| Guardrails | Configured input/output evaluation, blocking/redaction/masking, decision metadata | Choose prompts, judge endpoint, ranks and phases; assess classifier quality |
| Usage and cost | Provider/native usage capture, missing-call status, estimates, judge/agent breakdown | Return usage; configure supported clients; provide remote worker usage where needed |
| Tracing | Supported native integration toggle, shared lifecycle spans and trace tags | Use supported instrumentable clients; custom unsupported operations need instrumentation |
| Evaluation | Scorer loading, golden/adversarial checks, thresholds and deployment gates | Supply YAML rubrics, representative fixtures and correct score scales |
| History / memory | Optional session persistence and user-memory store | Establish trusted user/thread identity and access control; choose retention policy |
| Packaging | Team code/config staging, dependencies, asset mappings, resource declarations | Declare dependencies and exact resource/asset locations |
| Deployment | Shared registration, pre-evaluation, deployment, smoke and post-evaluation pipeline | Workspace auth, permissions, Jenkins identity and resource provisioning |
| Error lifecycle | Deadlines, request finalization, stage/error tags and resource cleanup | Tool retries/idempotency, provider timeouts and user-facing application recovery |

An observer is not a substitute for native tracing. Turning on a flag does not
invent spans inside arbitrary customer code. Native autologging can instrument
supported SDK/framework calls without editing those calls. Remote worker trace
internals need trace propagation or separate trace inspection. Private chain of
thought is not a supported observability output; inspect tool calls, routing,
public results and errors instead.

## Request and response sequences

### Nonstreaming

```mermaid
sequenceDiagram
  autonumber
  participant U as Caller
  participant S as MLflow serving loader
  participant W as CostTrackingResponsesModel
  participant M as AgentOPSMiddleware / AgentOPSBase
  participant G as GuardrailMiddleware
  participant T as Team target adapter
  participant P as Persistence / MLflow
  U->>S: Responses request
  S->>W: predict(request)
  W->>W: run_sync(apredict(request))
  W->>M: execute(request, invoke=adapter.invoke)
  M->>M: RequestContext.scope(), identity, history/memory
  M->>G: process_request(request, context)
  alt Input blocked or judge unavailable
    G-->>M: blocked decision
    M-->>W: blocked response and decision metadata
  else Input allowed / masked
    G-->>M: checked request
    M->>T: adapter.invoke(request, context)
    T->>T: Target predict/apredict or supported raw hook
    T-->>M: normalized ResponsesAgentResponse
    M->>G: process_response(response, context)
    G-->>M: checked response / block
    M->>P: Usage/cost, trace tags, history persistence
    M-->>W: final response and custom_outputs
  end
  W-->>S: ResponsesAgentResponse
  S-->>U: JSON output array
```

### Streaming

```mermaid
sequenceDiagram
  autonumber
  participant U as Caller
  participant S as MLflow serving loader
  participant W as CostTrackingResponsesModel
  participant M as Shared middleware lifecycle
  participant G as Output guardrails
  participant T as Target adapter / team stream
  participant P as Usage / persistence / tracing
  U->>S: stream=true
  S->>W: iterate predict_stream(request)
  W->>W: iterate_async_sync(apredict_stream)
  W->>M: execute_stream(invoke, stream)
  M->>M: Request scope, history/memory, input guardrails
  alt Input allowed
    M->>T: adapter.stream(request, context)
    loop Target events
      T-->>M: public text delta / terminal item
      alt Incremental output policies compatible
        M->>G: process_stream(events)
        G->>G: Judge previous + current block; retain PII tail
        G-->>U: approved/masked delta through wrapper and loader
      else Full-response checks / buffering required
        M->>M: retain output until complete
      end
    end
    M->>G: complete remaining checks / validate terminal text
    M->>P: finalize usage, metadata and persistence
    M-->>W: terminal output item with final custom_outputs
    W-->>S: ResponsesAgentStreamEvent
    S-->>U: final checked event
  else Input blocked
    M-->>U: blocked terminal output through wrapper and loader
  end
  Note over M,T: Owned iterator close unwinds resources; HTTP disconnect propagation is a separate transport check
```

`iterate_async_sync` exposes an async stream to MLflow's synchronous iterator
interface. Blocking target generators use `iterate_blocking` to run off the
async event loop. These are bridges, not extra model calls. Only consumer demand
advances the bridges. MLflow's installed loader calls `predict()` and iterates
`predict_stream()` directly; making those public methods async without an
awaiting loader would break serving. Async execution remains inside the wrapper.
Targets may implement ordinary `predict` and `predict_stream`; async variants
are optional. A nonstreaming target falls back to one prediction and completed
output. It cannot acquire progressive generation through a wrapper alone.

## Team project structure

```text
src/teams/my-agent/
├── config.yaml                         # one nonsplit team configuration
├── agent/
│   ├── MyAgent.py                       # target class (or nested package)
│   └── workers/                        # optional team tools/workers
├── configs/
│   ├── prompts.json                    # optional team-owned assets
│   └── requirements.lock              # dependencies when selected
├── scorers/
│   └── domain/
│       └── answer_quality.yaml         # declarative custom scorer
├── fixtures/
│   ├── golden_dataset.json
│   └── adversarial_dataset.json
└── deployment/
    └── databricks.yml                  # team bundle invoking shared pipeline
```

The concrete working example is
[`platform-intelligence-supervisor`](../../src/teams/platform-intelligence-supervisor).
`workers/`, prompts and scorers are optional when unused. Do not copy unrelated
workers or framework deployment/evaluation implementations into the agent.

Set both `inference.target_module` and `target_class` to use an explicit target;
module names are dotted imports relative to `agent/`, without `.py`. For
`agent/nested/supervisor.py`, use `nested.supervisor`. The class is selected by
name, not by whether it is a supervisor. When the explicit pair is incomplete or
absent, conventional `Agent.py` loading applies (`ChatModel` by default; a
provided class name is retained). A complete but invalid explicit target should
be fixed, not silently replaced. No `Agent.py` or team `set_model()` is needed
for a valid explicit target registered through the shared wrapper.

For nested implementations whose existing code reads prompts relative to
`__file__`, use `model.asset_mappings` to reproduce the expected layout. Packaging
cannot infer arbitrary file reads. For example, code in `agent/nested/` expecting
`../configs/prompts.json` needs a copy under `agent/configs/`:

```yaml
model:
  asset_mappings:
    - source: configs
      destination: agent/configs
```

Sources are team-relative. Destinations must be new paths below `agent/`.
Traversal, outside symlinks and overwriting existing paths are rejected. This
preserves team code without changing its prompt-loading logic.

## Configuration reference

Configuration is ordinary YAML, not a global schema that interprets every key.
The consumer and pipeline stage matter. Omitted deployment values can fall back
to bundle/notebook parameters; nonempty pipeline overrides win over team settings.
Team settings take precedence over shared defaults in target/fixture selection.
Check the selected bundle's parameters as well as this runtime reference.

### Identity, target and lifecycle

| Setting | Values/default or requirement | Behavior |
|---|---|---|
| `agent.name` | Required for team pipeline | Logical agent identity |
| `agent.version`, `description` | Version defaults to `0.0.0` in base; description text | Tags/metadata; not registered-model numeric version |
| `inference.target_module` | Dotted module, no extension | Explicit implementation location under `agent/` |
| `inference.target_class` | Python class name; conventional `ChatModel` | Target class; must be constructible by loader |
| `inference.target_protocol` | `responses` (default), `chat_completions` | Public target adapter |
| `inference.max_stream_chars` | Default 1,000,000 characters for Chat Completions adapter | Bounds assembled stream content/tool arguments; see adapter for exact accounting |
| `middleware.timeout_seconds` | Optional positive seconds | Shared request deadline; does not forcibly interrupt arbitrary blocking Python |
| `middleware.streaming.output_mode` | `buffered` (default), `passthrough` | Buffer fallback versus progressive forwarding; guardrails can require buffering or use their compatible incremental path |
| `pipeline.request_timeout_seconds` | Default 240 | Pipeline inference client timeout, separate from runtime deadline |
| `pipeline.sanity_queries.pre_deployment`, `.deployment` | Query strings | Stage-specific smoke inputs |
| `smoke_test.test_queries` | Named query strings | Smoke-test scenarios; selected notebook determines checks |

Responses targets accept the MLflow Responses request. Chat Completions targets
accept `messages` and supported `custom_inputs`, returning decoded SDK objects
or dictionaries/chunks. The adapter supports one completion choice and function
calls; it converts the target's public response, not every internal supervisor
model call. Incomplete/error/refusal conditions are not successful final text.

### Guardrails

Use `guardrails.policies` for the current policy implementation. Do not mix the
old `pre_llm` / `post_llm` configuration into this schema. Legacy files remain
for compatibility but are not the recommended supervisor configuration.

| Setting | Options/default | Meaning |
|---|---|---|
| `guardrails.enabled` | Boolean | Enable middleware checks |
| `guardrails.stream_chunk_chars` | Positive integer, 256; supervisor 1024 | Threshold of pending characters before incremental evaluation |
| `guardrails.max_evaluation_chars` | Positive integer, 64000 | Maximum text per evaluation; excess fails closed |
| `policies[].name` | Required unique string | Policy identity in spans and decisions |
| `policies[].type` | `pii`, `unsafe`, `jailbreak`, `hallucination`, `custom` / explicit team policy label | Select PII or built-in prompt; other labels require an explicit judge prompt |
| `enabled` | Boolean, true | Disable one policy without removing its YAML |
| `rank` | Integer, 0 | Lower first on input, last on output; 1/2/3 valid |
| `phases` | `[input]`, `[output]`, `[input, output]` (default) | Request and/or response checks |
| `conversation_window` | Positive integer, 1 | Recent user turns plus subsequent messages for input evaluation |
| `engine` | `deterministic` for PII, `llm` otherwise | Enforced engine/type pairing |
| `model` | Required for LLM checks | Judge serving endpoint; omit for PII |
| `prompt` | Built in for unsafe/jailbreak/hallucination; required for custom | Judge classification instructions; omit for PII |
| `action` | PII: `mask` default or `block`; LLM: `block` default or `redact` | Enforcement when flagged; LLM redaction requires valid replacement and recheck |
| `response_evaluation` | `full` default, `streaming` | Output release policy; no effect on input-only checks |
| `timeout_seconds` | Positive number, 30 | Judge evaluation deadline |
| `max_tokens` | Positive integer, 1024 | Judge generation limit |
| `classifications` | Optional supported PII tag list, default all | Restrict deterministic sensitive-data checks |

Types: `unsafe` classifies harmful content; `jailbreak` classifies instruction
bypass/injection; `hallucination` evaluates unsupported factual claims (provide
reference evidence; the judge is not an independent fact-verification service).
PII covers email, IP, MAC, VIN, credit card, IBAN, phone, SSN, ITIN, passport,
bank-account, UK NHS and UK National Insurance formats. See the
[exact formats and classification tags](../development/sensitive-data-formats.md).

```yaml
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
    - name: production_change_approval
      type: custom
      rank: 2
      phases: [input]
      model: <judge-serving-endpoint>
      action: block
      prompt: |
        Flag requests explicitly asking to bypass required production change
        approvals or audit logging. Allow approval-process explanations,
        approved plans, troubleshooting and non-production tests.
```

Judge result: `flagged` boolean, optional `confidence` in [0,1], and `reason`
required when flagged. Confidence does not define a threshold. Invalid, failed
or timed-out evaluations fail closed. Decisions are exposed under
`custom_outputs.guardrails.evaluations` with name/type/phase/action/status,
flagged/blocked, and applicable reason/confidence/masking fields.

Incremental output requires compatible policies: streaming LLM block and/or
streaming deterministic PII mask. Other combinations buffer. The judge checks
previous plus current raw blocks; PII retains a conservative 512-character tail
and scans the raw prefix. Full evaluation checks the complete response before
release. A valid terminal event flushes the remainder; **no 500 ms pause flush
exists**. Already delivered text cannot be retracted. Raw EOF without the
required terminal item fails closed. Distant cross-block intent is outside the
two-block context. Judge calls add latency and paid token usage.

### Tracing, token usage and costs

| Setting | Options/default | Behavior |
|---|---|---|
| `tracing.instrumentation.enabled` | Boolean | Enable/disable selected native MLflow integration |
| `tracing.instrumentation.integration` | `langchain`, `openai` | LangGraph/ChatDatabricks use LangChain integration; compatible OpenAI SDK clients use OpenAI integration |
| `tracing.exporter` | `experiment`, `inference_table`; omitted leaves destination unchanged | Select explicit experiment destination or platform/default routing |
| `tracing.experiment_name` | Workspace experiment path | Pipeline resolves/creates ID; no fixed ID required in a fresh workspace |
| `tracing.experiment_id` | Resolved existing ID | Runtime destination; `MLFLOW_EXPERIMENT_ID` takes precedence |
| `tracing.default_tags` | String-keyed mapping | Team/system metadata on traces |
| `tracing.uc_trace_storage_enabled` | Boolean, false in team resolver | Optional Unity Catalog trace storage provisioning |
| `tracing.sql_warehouse_id` / `sql_warehouse_name` | Accessible warehouse ID/name | SQL execution for tracing setup; names resolved to one accessible warehouse |
| `tracing.schema`, `table_prefix` | Defaults from audit schema/agent name | UC trace storage names |

Model choice is separate from client integration: a Claude model accessed through
ChatDatabricks uses LangChain instrumentation. A Claude model through a compatible
OpenAI client uses OpenAI instrumentation. Direct unsupported SDKs are not made
observable by selecting an unrelated integration. Native autolog patches are
process-wide; select integration at model load time.

Usage tags include `agentops.tokens.prompt/completion/total`,
`agentops.llm_requests` and `agentops.cost_usd`; breakdowns use
`agentops.tokens.agent.*`, `agentops.tokens.guardrail.*`,
`agentops.llm_requests.agent/guardrail` and
`agentops.cost.agent_usd/guardrail_usd`. Inspect `agentops.usage.status`,
`agentops.usage.missing_local_model_calls` and `agentops.usage.scope` before
interpreting a total. `complete` means complete for that reported scope.

Costs use configured rate-card estimates where available; they are not an
invoice. There is no generic hard spending cap implied by tracking. Supervisor
streaming clients must request usage. The shared LangChain setup includes a
version-scoped normalization for databricks-langchain 0.8.0's duplicated
cumulative usage chunks. This preserves text and avoids counting usage twice.
Remote aggregate usage support lives in `observability/remote_usage.py`; a remote
endpoint name alone does not expose its internal calls. Distributed traces also
need propagation. Never sum remote aggregates and the same joined leaf spans.

### Evaluation and custom scorers

| Setting | Options / meaning |
|---|---|
| `evaluation.scorer_mode` | `builtin`, `llm_judge`, `domain`, comma-separated groups, or `all` |
| `evaluation.judge_model` | Judge endpoint for judge-backed evaluation |
| `evaluation.quality_gate_threshold` | Global fallback; choose according to score scale, not a universal percentage |
| `evaluation.builtin_scorers` | Per-scorer enabled/config: guidelines (`name`, `rules`), correctness, relevance_to_query, safety, retrieval_groundedness |
| `evaluation.llm_judge_scorers` | Named judge scorers with weights/thresholds; existing framework rubric definitions |
| `evaluation.domain_scorers[]` | Team selection by `name`; `enabled`, `type`, `weight`, `threshold` overrides |
| `evaluation.production_monitoring.enabled` | Continuous monitoring control, separate from offline evaluation |
| `.sample_rate`, `.safety_sample_rate` | Fractions of live traces to score; omitted values use pipeline defaults |
| `.results_table` | Monitoring result table, default `production_quality_scores` in team resolver |

Place domain definitions in `scorers/domain/*.yaml`. Supported declarative types:
`guidelines`, `rubric`, `keyword`, `expected_facts`, `expected_output`. Use rubric
criteria and explicit score anchors for numeric 1–5 judgments. Boolean/pass-rate
scorers and numeric scorers need thresholds on their own scales. A listed name
without its definition does not supply a custom rubric. Example:

```yaml
# scorers/domain/answer_quality.yaml
name: answer_quality
type: rubric
enabled: true
weight: 1.0
threshold: 4.0
criteria: Assess whether the answer is supported by the supplied tool evidence.
rubric: |
  - 1: Contradicts the evidence or invents facts.
  - 2: Major unsupported claims.
  - 3: Mostly grounded but important gaps remain.
  - 4: Grounded and relevant with minor omissions.
  - 5: Complete, grounded and clear about unresolved inputs.
```

Select it with `evaluation.scorer_mode: domain` and an entry named
`answer_quality` in `domain_scorers`. Team golden/adversarial fixtures are used
when present; shared fixtures are the fallback when absent. Keep fixture columns
consistent with the selected scorer (inputs and expected response/facts/output
as applicable). Runtime guardrails enforce release; evaluation scorers assess
quality and gates. They are separate even if both use LLM judges. Remote
production-monitoring registration cannot serialize every local custom scorer
closure; do not assume every offline rubric is deployable as a live monitor.

### Session history and long-term memory

| Setting | Values/default | Behavior |
|---|---|---|
| `session_history.enabled` | false by default | Enable framework session persistence/recall |
| `session_history.lakebase.enabled` | Boolean | Enable DatabricksStore backend with session history |
| `.project`, `.branch` | Project name; branch defaults to `production` | Lakebase Autoscaling destination |
| `session_history.unity_catalog.enabled` | Boolean | Append-only session table backend |
| `.table` | `session_history` | Session table name |
| `.warehouse_id` / `.warehouse_name` | ID, `auto`, or resolvable name | SQL backend; `SQL_WAREHOUSE_ID` overrides ID |
| `long_term_memory.enabled` | false | User memory recall/storage through configured Lakebase store |
| Top-level `catalog`, `schema` | Database identifiers | SessionStore UC table qualification; distinguish deployment `naming.*` |

Pass stable `custom_inputs.thread_id` (or `session_id`) for sessions and trusted
`user_id` for cross-session user memory. An email typed by a user is not proof of
identity; the authenticated App must authorize history access. Configure the
Lakebase destination when enabling memory. Automatic store-backed recall is
not the same as a team agent explicitly curating a file-style tool workspace.
The current supervisor disables shared history and long-term memory. Setting
false does not mean an external App's history is deleted or configured here.

### Registration, resources, assets and dependencies

| Setting | Options / behavior |
|---|---|
| `model.resources[]` | `type`: `serving_endpoint`, `genie_space`, `vector_search_index` |
| Resource `name` / `name_from` | Exactly one: literal resource or dotted config binding |
| Resource `when`, `when_not` | Mapping of dotted config paths to equality/exclusion conditions |
| `model.auth_policy.user_api_scopes` | Explicit nonempty delegated-user API scopes, e.g. `genie`, `sql`; otherwise resource-based system auth |
| `model.asset_mappings[]` | `source` and `destination`, team-relative to packaged `agent/` layout |
| `model.pip_dependencies_file` | Team dependency file, e.g. `configs/requirements.lock` |
| `model.pip_dependencies` | Explicit package list; top-level `pip_dependencies` is legacy fallback |
| `model.pip_dependency_mode` | `extend` default or `replace`; combine with shared requirements or use team dependency set |
| `model.prompt_registry_enabled` | Boolean, true by default; registration prompt registry option |
| `model.env_pack` | Boolean, true by default; package registration environment for serving |
| `model.promote_on_registration` | Boolean, true by default; registration promotion/alias control; deployment is a separate step |

Enabled LLM guardrail endpoints are added to registered resources and deduplicated.
A Genie space declaration uses a space ID, not a serving endpoint name. `name_from`
allows arbitrarily many resource declarations: it is not limited to two workers.
Declaring resources does not grant missing Genie/SQL/table permissions. Delegated
OBO calls require the supported user-credentials client and caller permissions;
an OAuth deployment service principal and a runtime user identity are distinct.

### Deployment, naming and pipeline

| Setting | Options / behavior |
|---|---|
| `naming.catalog` | Deployment UC catalog |
| `naming.schema` | Defaults to agent name in team resolver |
| `naming.audit_schema` | Defaults to `<agent_name>_audit` |
| `naming.agent_endpoint` | Endpoint name; legacy `chatbot`, then agent name fallback |
| `deployment.environment_vars` | Serving-runtime environment map, including supported secret references |
| `deployment.serving_scale_to_zero` | Boolean; omitted falls back to pipeline config |
| `deployment.champion.model_version` | Selected registered-model version |
| `.workload_size`, `.traffic_percentage` | Supported serving compute size and routing share |
| `deployment.challenger.enabled` | Enable optional challenger deployment |
| `.model_version`, `.workload_size`, `.traffic_percentage` | Challenger version/compute/traffic |
| `deployment.ai_gateway.safety_enabled` | Platform Gateway safety filter; separate from AgentOPS guardrails |
| `.inference_tables_enabled` | Platform request/response payload logging |
| `.usage_tracking_enabled` | Gateway usage tracking, distinct from local model-span accounting |
| `.rate_limit_per_user_per_minute` | Gateway per-user request rate |
| `.rate_limit_per_endpoint_per_minute` | Gateway per-endpoint request rate |

Missing deployment values are left unset by the team resolver so the selected
bundle/notebook defaults can apply. Traffic percentages must form a valid platform
routing configuration. Scale-to-zero can introduce cold-start delay.

The team bundle invokes shared stages: vector-search setup (skip when unnecessary),
registration, pre-deployment evaluation, deployment, smoke test, post-deployment
evaluation. Bundle job/task/environment settings follow the Databricks bundle
schema, not runtime `config.yaml`. The supervisor example includes catalog,
schema, audit_schema, agent_name, team_name, environment, agent_endpoint,
vs_endpoint, vs_index, evaluation table parameters, vector-search skip flags and
UC tracing control. Review `deployment/databricks.yml` for their selected defaults,
notebooks, task timeouts, dependencies and compute environment.

Jenkins authenticates the deployment process. Its credentials are not
automatically available inside model serving. Bundle `run_as` sets job execution
identity; it does not alone supply every runtime dependency credential. Prefer
supported declared-resource authentication and OBO where appropriate; runtime
OAuth client ID/secret is a distinct fallback requiring deliberate configuration.
Do not copy FEVM host/resource IDs or secret scopes to a customer workspace.

### Team-owned settings and optional default-agent controls

`supervisor.*` is consumed by the team's supervisor, not a universal AgentOPS
orchestration contract. Current example:

| Setting | Example meaning |
|---|---|
| `llm.endpoint` | Supervisor model endpoint; also used by shared resource/pricing resolution |
| `llm.api` | Team model client route (`model_serving` in this supervisor) |
| `llm.max_tokens` | Supervisor generation budget, currently 8192; only effective when target passes it to client |
| `supervisor.max_steps` | Team graph recursion/step bound, currently 12 |
| `supervisor.timeout_seconds` | Team orchestration timeout, currently 210 |
| `supervisor.workers.platform_engineering.endpoint_name` | Existing remote platform worker serving endpoint |
| `supervisor.workers.cost_intelligence.space_id` | Genie space used by team conversations worker |

The supplied default single agent also consumes `system_prompt`,
`llm.responses_api`, `temperature`, `max_history_turns`, `max_retrieval_turns`,
`tools.calculator/timestamp/sql_formatter/cluster_sizing` and vector search
`endpoint`, `index`, `num_results`, `search_type`, `columns`,
`reranker_enabled`, `reranker_model`. These are features of that implementation;
adding them does not modify arbitrary team targets. Team resolution also supports
`vector_search.primary` and `vector_search.indexes` for primary resource selection.

Observer/context-signing settings from older supervisor implementations are not
requirements of this clean supervisor. Configure them only if code consuming
them is actually present. A signing key authenticates App-supplied context; it
is not interchangeable with an unkeyed user hash or deployment authentication.

## Operating and validating an agent

1. Select an explicit workspace/CLI profile and verify permissions.
2. Supply a valid target pair or conventional entry, dependencies and packaged assets.
3. Add resource declarations, judge policies, domain rubrics and representative fixtures.
4. Validate the selected bundle and run the shared pipeline using the team name.
5. Confirm both endpoint `READY` and `config_update: NOT_UPDATING`, plus intended
   version traffic. An old ready version may serve while an update is building.
6. Test nonstreaming and progressive streaming, allowed/blocked inputs, PII across
   chunk boundaries and long worker requests. Test custom policies with real judges.
7. Inspect final `custom_outputs` tags/decisions and the corresponding trace.
   Reconcile leaf model spans once against agent/judge totals; do not sum parent
   aggregate spans. Validate reported scope before estimating costs.
8. Test cancellation at iterator and HTTP transport boundaries separately.
   A generator-close regression alone does not prove a client disconnect stops
   platform execution. Inspect cleanup traces and incomplete persistence behavior.

On 2026-11-30, two version-8 FEVM progressive traces passed independent native
span reconciliation: all three supervisor spans and every judge span matched
reported input/output/total counts and request counts. Evidence:
[native span reconciliation](../development/guardrail-fevm-validation/stream-lifecycle/native-span-reconciliation.json).
This does not verify billing, remote worker usage, HTTP disconnects or the newly
added custom approval policy's live classification. That custom policy is in the
branch but not in the tested version-8 deployment.

For deeper contracts see [request lifecycle](../development/agentops-request-lifecycle.md),
[onboarding](../development/agent-onboarding.md),
[guardrail guide](../development/llm-guardrails.md), and the
[customer migration checklist](../development/guardrail-fevm-validation/customer-migration-checklist.md).

### Environment variables and request metadata

| Variable / input | Purpose |
|---|---|
| `DATABRICKS_CONFIG_PROFILE` | Explicit local/CI workspace profile selection; pass `--profile` to CLI operations |
| `DATABRICKS_HOST` | Workspace URL for runtime/CI auth when required by selected auth method |
| `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET` | OAuth machine credentials only when that authentication method is selected; use secret references for serving |
| `DATABRICKS_TOKEN` | Token authentication fallback used by some clients; not an alternative to authorizing downstream resources |
| `MLFLOW_EXPERIMENT_ID` | Resolved runtime experiment; pipeline registration supplies this rather than requiring a preknown ID |
| `SQL_WAREHOUSE_ID` | Overrides SessionStore SQL warehouse selection |
| `AGENTOPS_ENVIRONMENT` | Optional environment label used for metadata; not an authorization boundary |
| `custom_inputs.thread_id` / `session_id` | Request conversation identity; keep stable across follow-ups |
| `custom_inputs.user_id` | User memory identity; derive and authorize at the trusted application boundary |
| `custom_inputs.tags` | Request trace metadata; framework-owned tags may override it |
| `custom_inputs.stream_activity` | Opt in to supported public activity events; does not expose hidden reasoning |

### Source map for maintainers

| Area | Implementation |
|---|---|
| Team values and override resolution | `src/framework/team_config.py` |
| Target entry selection | `src/framework/inference/target_loader.py` |
| Serving wrapper and adapter | `src/framework/inference/cost_tracking_model.py`, `agent_middleware.py`, `chat_completions.py` |
| Request lifecycle / errors / async boundaries | `src/framework/agent_base.py`, `inference/request_context.py`, `async_runtime.py`, `stream_tracing.py` |
| Policy schema and enforcement | `src/framework/guardrails/judge_middleware.py`, `judge.py`, `pii.py` |
| Resources, auth and dependencies | `src/framework/model_resources.py` |
| Asset layout | `src/framework/inference/packaging.py` |
| Native instrumentation and usage | `src/framework/observability/tracing.py`, `usage_tracking.py`, `token_usage.py`, `remote_usage.py` |
| Scorer selection / gates | `src/agent_development/agent_evaluation/evaluation/scorer_loader.py`, `src/framework/evaluation/evaluation_pipeline.py` |
| Session persistence | `src/framework/session/session_store.py` |
| Pipeline lifecycle | `src/agent_development/agent/notebooks/RegisterModel.py`, shared evaluation/deployment notebooks and selected bundle |

The active schema is intentionally nonsplit. Legacy implementations and bundle
variables may expose additional controls; use their source/defaults rather than
assuming they are equivalent runtime policies. This reference covers the current
shared configuration surfaces and the clean supervisor's consumed settings.
