# AgentOPS onboarding portal

A separate Databricks App for preparing team packages. It does not change the agent
runtime or own the team's graph, models, tools, or workers.

## Implemented

- Guided ZIP upload, nested Python class discovery using AST (no agent imports).
- ResponsesAgent / Chat Completions public protocol selection.
- Framework-validated PII, unsafe, jailbreak, hallucination and custom guardrails.
  Includes rank, input/output phases, conversation window, judge prompt/model,
  mask/block/redact where supported, and streaming/full evaluation.
- Custom rubric YAML scorers with score anchors, weights and passing thresholds.
- Golden/adversarial JSON fixtures with request strings.
- Structural validation and downloadable nonsplit team packages with checksums.
- Owner-scoped drafts and immutable configuration revisions with optimistic locking.
- Dedicated Lakebase storage in deployed mode. Explicit, temporary memory mode locally.

Validation does not run agent code, evaluate answer quality, verify credentials,
or check deployed resource permissions. Pipeline launch and evaluation execution
are not connected. Existing runtime configuration outside the edited sections is
preserved. Selecting new scorers replaces the uploaded domain YAML scorer set;
selecting none preserves existing scorer configuration. Review uploaded packages
for credentials before submitting them; no secret-entry controls are provided.

For this bounded MVP, ZIP bytes (10 MiB maximum) live in Lakebase with their draft;
revisions hold configuration and refer to the unchanged source archive. Large-file
storage in UC Volumes, retention/quotas, draft listing, collaboration, audit events,
and administrator-approved pipeline targets remain follow-up work.

## Local development

From the repository root, install `projects/agentops-portal/requirements.txt` in a virtual environment:

```sh
PORTAL_LOCAL_MODE=true PYTHONPATH=src:projects/agentops-portal python projects/agentops-portal/app.py
PYTHONPATH=src:projects/agentops-portal pytest tests/portal -q
```

Open http://localhost:8000. Local memory is discarded at restart. Deployed mode
requires the Databricks Apps authenticated `x-forwarded-user` identity, and never
falls back to memory. Local mode must only be used on a trusted local machine.
Do not expose the standalone server directly to untrusted networks.

ZIP root layout:

```text
agent/
  nested/
    supervisor.py
configs/                 # optional team prompts/assets
config.yaml              # optional existing nonsplit config
scorers/domain/           # optional existing scorer YAML
fixtures/                # optional existing fixtures
```

## Databricks Apps runtime

The App service principal creates and owns the fresh `agentops_portal` Lakebase
schema. The platform injects PGHOST, PGUSER and PGDATABASE. The bundle config
supplies LAKEBASE_ENDPOINT. New pooled connections obtain OAuth credentials,
require TLS and recycle after 40 minutes. No database password is stored in YAML.
The server binds to DATABRICKS_APP_PORT, defaulting to 8000 locally.

See **Dedicated project and bundle deployment** below for deployment commands.

## Boundaries and next iteration

Uploaded code is inspected and repackaged, never imported or executed by the
portal. ZIPs reject traversal, symlinks, duplicate paths, encryption, more than
1,000 entries and expanded size above 40 MiB. Static inspection finds top-level
classes; imported aliases and dynamically generated classes require later support.
Only the team's existing pipeline should execute or deploy uploaded packages.
Framework guardrail validation is authoritative. Rubric/data form validation is
portal-specific and emits the existing framework YAML/JSON formats.

## Guided design

The live UI uses the approved guided-onboarding composition: sidebar navigation,
connected progress steps, compact policy/scorer rows, modal editors, output release
controls, and a live integration summary. Preview sample names/counts are replaced
with actual draft values. Policy switches enable/disable a policy without deleting
its settings. Cancelling or pressing Escape in an editor restores its prior values.
The final step says **Review & export** because pipeline launch is not connected.
Organization controls are visibly disabled until implemented.

The browser test also checks policy switches, cancelling edits, global release
mode changes, and a 390px mobile viewport without horizontal overflow:

```sh
python tests/portal/browser_smoke.py
python tests/portal/browser_smoke.py --profile <profile> --url <app-url>
```

The cloud browser test creates a retained test draft; it does not invoke agents.

## Dedicated project and bundle deployment

This project is managed independently of the agent-serving pipeline. Run commands
from `projects/agentops-portal`. It uses the repository's shared validators;
`prepare.py` copies their exact sources into ignored `build/`, without importing
team agents. The bundle artifact build runs preparation automatically.

```sh
# Existing portal only, once per target/state location:
databricks bundle deployment bind portal agentops-portal -t fevm --profile fevm-naren --auto-approve
# Validate, upload/update the app resource, then start a source deployment:
databricks bundle validate --strict -t fevm --profile fevm-naren
databricks bundle deploy -t fevm --profile fevm-naren
databricks bundle run portal -t fevm --profile fevm-naren
```

`bundle deploy` manages the App resource and uploads source. `bundle run portal`
starts the application source deployment. Both are needed for a complete rollout.
The existing app remains attached to its dedicated Lakebase project. The bundle
does not create or destroy that project, and does not deploy inference endpoints.

For another workspace, use target `dev`, select its CLI profile explicitly and
supply `app_name`, `lakebase_branch`, `lakebase_database`, and `lakebase_endpoint`
through bundle variable overrides. The Lakebase project must already exist.
Jenkins can use the same validate/deploy/run commands with its configured
Databricks authentication; no credentials belong in these YAML files.

`resources/portal.apps.yml` is the resource definition, `databricks.yml` holds
variables and targets, and `app.yaml` defines the default local/UI start command.
The bundle supplies the resolved Lakebase endpoint in the deployed App config.
