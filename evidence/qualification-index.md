# Qualification record

All content in this directory is synthetic or redacted configuration/host metadata. No backup archive, encryption key, authentication token or live report is tracked. Exact source qualification before the evidence handoff commit: `f3d881cc31ae80472bb199239b49f8186d7c0eb6`.

| Evidence | Exact command / conditions | Result |
|---|---|---|
| `baseline.json`, `baseline.md` | `PYTHONPATH=backend /tmp/ofc-hardening-venv/bin/python scripts/baseline.py`, reviewed commit, disposable TestClient and stub model | Baseline flow passed; security weaknesses demonstrated |
| `release-tests.json`, `release-test-*.log`, `pytest.xml`, `playwright.json` | `OFC_PYTHON=/tmp/ofc-hardening-venv/bin/python scripts/release-test --full --diagnostic-without-nnp --scan` | 40 pytest cases, 2 component tests and browser workflow passed; includes PostgreSQL/MySQL containers, container builds and diagnostic installation |
| `connector-*.json` | Invoked by release-test with `OFC_TEST_CONNECTORS=1` | Actual read-only identities and bounded expensive queries passed on pinned engine images |
| `deployment.json` | `python scripts/deployment_trial.py --api-image ofc-api:f3d881cc31ae80472bb199239b49f8186d7c0eb6 --ui-image ofc-ui:f3d881cc31ae80472bb199239b49f8186d7c0eb6 --diagnostic-without-nnp --output evidence/deployment.json` | Small-fixture generation/review/exports, steady/burst reads, restart, backup and fresh-instance restore passed; strict host security not qualified |
| `host-security.json` | Minimal `docker run --security-opt no-new-privileges:true` through both access paths to Spock | Failed before process start; production option preserved |
| `storage-pressure.json` | `python scripts/storage_pressure_trial.py --image ofc-api:f3d881cc31ae80472bb199239b49f8186d7c0eb6 --output evidence/storage-pressure.json` | Actual disposable 300 MiB tmpfs: readiness 503 under pressure, 200 after cleanup, SQLite integrity OK |
| `image-*-final-audit.json`, `image-*-sbom.cdx.json`, `image-scan-summary.json` | Set both `OFC_*_IMAGE` to the exact tags above, then `scripts/scan-images`; scanner digest is pinned in the script | Web clean; API unpatched findings remain, not accepted |
| `python-audit-after.json`, `npm-audit-after.json` | `pip-audit --local --format json`, `npm audit --json` | No known application/build-environment package vulnerabilities; this does not cover OS packages |
| `python-sbom.cdx.json`, `frontend-sbom.cdx.json` | `pip-audit --local --format cyclonedx-json`; `npm sbom --sbom-format=cyclonedx` | Build/test environment SBOMs; runtime SBOMs are the image-specific files |
| `representative.docx/.html/.pdf`, `representative-reader.png`, `reader.log` | DOCX regression fixture, converted by LibreOffice 26.8.3.1 in disposable pinned Python base with reader packages; `pdftoppm -scale-to 1200 -png -singlefile` | Structure checks and visual inspection passed: tables/logo/header/footer; offline HTML has embedded validated raster only |
| `model-verification.json`, `spark-serving-*.json`, `spock-endpoints.json` | Read-only Kubernetes deployment/Service/Ingress/ConfigMap selections, backend URL environment allowlist, Ollama metadata, listener and TCP checks from Spock | Intended LAN-only Qwen endpoint/artifact/placement remains unverified. Zero real-model requests; no service/listener changes |
| `hardware.json` | Read-only hostname, CPU/memory and `nvidia-smi` query | Spock, Ryzen 7900X, 24 logical CPUs, ~123 GiB RAM, RTX 5090; existing services left running |

Earlier failed diagnostic JSON files and before-audit reports are intentionally retained. `trial-history.md` explains corrections. Compare commit fields before using a measurement. `deployment-diagnostic.json` records an earlier failed burst and is not the final result.

The offline bundle's manifest provides the handoff candidate SHA, exact image IDs, wheel inventory and checksums. Its `qualification/` directory records the final image-tag repeat and scans. A separate machine physically disconnected from the LAN was not used. Independent defensive review, previous-release rollback, real-model load/quality and owner acceptance remain open; see the scorecard.
