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

From the repository root, install `apps/agentops-portal/requirements.txt` in a virtual environment:

```sh
PORTAL_LOCAL_MODE=true PYTHONPATH=src:apps/agentops-portal python apps/agentops-portal/app.py
PYTHONPATH=src:apps/agentops-portal pytest tests/portal -q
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

## Databricks Apps deployment

1. Create a dedicated Lakebase project and confirm its branch/database resource paths.
2. Run `python apps/agentops-portal/stage.py /tmp/new-portal-stage --lakebase-endpoint projects/<project>/branches/<branch>/endpoints/<endpoint>` with a new path.
   This stages exact shared validator sources, never a second implementation.
3. Attach a `postgres` App resource with `branch`, `database`, and
   `permission: CAN_CONNECT_AND_CREATE`. The App service principal must create
   the fresh `agentops_portal` schema first; do not initialize it as a local user.
4. Sync the stage directory to a dedicated workspace directory with
   `databricks sync <stage> <workspace-path> --profile <selected-profile>`.
5. Once App compute is running, deploy using
   `databricks apps deploy agentops-portal --source-code-path <workspace-path> --profile <selected-profile>`.

The platform injects `PGHOST`, `PGUSER`, `PGDATABASE` and App
service-principal authentication. The staging command sets `LAKEBASE_ENDPOINT` explicitly
from the confirmed endpoint resource path; it is not injected in every workspace. New pooled connections obtain fresh OAuth
credentials; connections recycle after 40 minutes and use required TLS.
No database password is placed in YAML. Pool size is capped at five.
`DATABRICKS_APP_PORT` is used for the server port.

`databricks.yml` is a bundle template copied into the **staged** source directory
with matching runtime settings. For bundle deployment, supply `lakebase_branch` and
`lakebase_database` variables. The Apps CLI validator currently detects Node
projects only, so Python/ASGI and browser tests are required for this app.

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
