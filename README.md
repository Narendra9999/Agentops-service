# AgentOPS — Agent Operations Framework

Production framework for deploying AI agents on Databricks with guardrails, evaluation, monitoring, and CI/CD.

See the [AgentOPS customer integration guide](docs/user-guide/agentops.md) for architecture, request/response diagrams, team structure and configuration options. A [printable PDF](docs/user-guide/AgentOPS-Customer-Integration-Guide.pdf) is also available.

## Quick Start

```bash
# 1. Configure
vim databricks.yml    # Set workspace URLs, catalogs, LLM endpoint

# 2. Test locally
python -m pytest tests/unit/ -v

# 3. Deploy
databricks bundle validate -t dev
databricks bundle deploy -t dev

# 4. Run the pipeline (one command — does everything)
databricks bundle run agentops_pipeline -t dev
```

The pipeline runs 6 chained steps — each tracked in audit tables:
```
vector_search_setup → register_model
  → pre_deployment_eval → deploy_agent → smoke_test → post_deployment_eval
```
Data ingestion and preprocessing are owned by the application teams and run
before the pipeline; vector_search_setup reuses any existing endpoint/index.

See [docs/agentops-setup.md](docs/agentops-setup.md) for the full setup guide.

## What's Included

| Component | Description |
|-----------|-------------|
| **Pipeline** | 8-step chained job: data prep → model → eval → endpoint → smoke test → post-eval |
| **Guardrails** | Pre/post LLM safety: PII, injection, toxicity, intent + AI Gateway safety filter |
| **Evaluation** | 7 LLM-as-judge scorers via mlflow.genai.evaluate(), quality gates, UC results table |
| **Audit** | Every pipeline step tracked with timing, status, records processed |
| **Monitoring** | Hourly trace metrics, drift detection, Lakehouse dashboards |
| **Iterative Improvement** | Expert feedback → MemAlign → GEPA prompt optimization |
| **Batch Inference** | Daily ai_query() with quarantine for blocked records |
| **Champion/Challenger** | A/B testing with traffic routing via AI Gateway |

## Resources Deployed

| Resource | Schedule | Tasks |
|----------|----------|-------|
| `agentops-pipeline` | Manual / CI/CD | 8 chained: ingestion → preprocessing → VS → register → pre-eval → deploy → smoke → post-eval |
| `agentops-monitoring` | Hourly | Trace metrics + guardrail stats + drift |
| `agentops-audit-aggregation` | Daily | Summarize guardrail events |
| `agentops-batch-inference` | Daily 6am | Batch queries through endpoint |

## Framework Version

**2.0.1** — `src/` layout, DAB-aligned, air-gapped compatible
# Agentops-service

Proposed architecture: [Multi-agent AgentOPS analysis and design](docs/design/multi-agent-agentops.md), with example configuration and evaluation scenarios. The runtime implementation is linked below; design examples describe the broader architecture.

### Platform intelligence multi-agent team

[`src/teams/platform-intelligence-supervisor`](src/teams/platform-intelligence-supervisor/README.md)
is the active team example. Its team-owned LangGraph supervisor calls an existing
Platform Engineering endpoint and an existing Genie agent. AgentOPS loads the
configured module and wraps the agent with shared middleware, guardrails,
tracing, usage handling, evaluation and deployment. Orchestration stays in team
code. See the team README for configuration and validation limits.
