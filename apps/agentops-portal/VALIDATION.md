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
