# Initial portal validation

Validated December 1, 2026 (UTC).

- [x] 18 Python tests passed in `tests/portal/test_portal.py`.
- [x] Chrome walkthrough passed: upload, nested target selection, PII policy,
  custom rubric scorer, structural validation, revision save, ZIP download.
- [x] Databricks bundle template validation passed with the dedicated Lakebase mappings.
- [x] Generated rubric YAML consumed by the existing shared scorer resolver.
- [x] Explicit target precedence and conventional Agent.py fallback checked.
- [x] Dedicated Lakebase project `agentops-portal` active.
- [x] New Databricks App `agentops-portal` deployed and serving authenticated requests.
- [x] Lakebase revision survived App redeployment.
- [x] Cloud upload, Lakebase revision save, reload and ZIP download returned HTTP 200.
- [x] Owner isolation, immutable revisions and conflicting-save rejection tested locally.
- [ ] Launch existing deployment/evaluation pipelines from UI (not implemented).
- [ ] Multi-user cloud ownership test (local API coverage only).
- [ ] Draft search/listing, retention and UC Volume artifact storage (future scope).

Cloud deployment: `01f1ed24b75d1262ab263dea8b02c053`.
Latest cloud smoke draft: `0f4a4108-fdc4-4b90-a5cd-52370503a60b`.
Earlier draft `8143a1e5-4f37-44cd-8efe-993b9bf09c79` remained available after redeployment.
Endpoint: https://agentops-portal-7474644082064164.aws.databricksapps.com

The first startup lacked LAKEBASE_ENDPOINT. Staging now requires the confirmed
endpoint path and writes it into app.yaml; the subsequent deployment passed.
No existing inference endpoints or shared framework runtime files were modified.

Re-run cloud validation with an explicitly chosen CLI profile:

```sh
python tests/portal/cloud_smoke.py --profile <profile> --url <app-url>
```

The cloud smoke test creates a small retained validation draft. It never invokes
an agent, judge, serving endpoint or deployment pipeline. Uploaded code is not executed.

## Guided-design alignment

Deployment `01f1ed35d2ee17d5935dfad5b888b1bb` succeeded.

- [x] Reused the approved guided-preview styling and composition.
- [x] Restored sidebar sections, connected circular stepper, compact policy rows,
  native modal editors, output release panel and right-hand integration summary.
- [x] Replaced preview values with actual draft details, enabled policy counts,
  scorer counts and uploaded test-case counts.
- [x] Verified policy switches, edit cancellation and global full/streaming controls.
- [x] Desktop and 390px mobile browser workflow passed locally and on the deployed App.
- [x] Authenticated cloud browser completed upload → policy → rubric → validation →
  Lakebase revision save → package download, with no JavaScript errors.
- [x] All 18 Python tests still pass; shared framework/backend code was unchanged.

The preview's concept selector, fictitious sample status, owner identity and deploy
action were replaced with the implemented guided workflow and actual draft state.
Pipeline launch remains unavailable and is not implied by the updated design.

## Dedicated bundle project

Portal moved from `apps/agentops-portal` to `projects/agentops-portal`.

- [x] Strict FEVM bundle validation passed.
- [x] Existing App bound to bundle resource `portal` without replacing its identity.
- [x] `bundle deploy` built shared validators and uploaded the app source.
- [x] `bundle run portal` started deployment `01f1ed9ffaab1321be0f288563fa2d3a` successfully.
- [x] Authenticated desktop/mobile UI workflow passed against the bundle deployment.
- [x] Existing supervisor draft remained accessible after migration.

Initial launch failed because a sync exclusion omitted the portal package from
build/. Removing that exclusion corrected the staged source; final deployment
and browser validation passed. Lakebase was reused, not recreated.

This validation concerns deployment of the portal itself. Running uploaded agents
through the agent-serving deployment pipeline remains separate future work.
