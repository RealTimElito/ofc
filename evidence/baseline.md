# Reviewed baseline

Reference and initial HEAD: `5cd9d8eb53582f4bb1f250fc2ff526f205f2cad0`; original branch `main`; tracked drift: none. Original untracked `data/ofc.db` was not read or modified. Work branch: `codex/production-hardening`, isolated sibling worktree. Managed worktree attachment was unavailable (app server client closed); ordinary Git worktree used.

Environment: Python 3.12.12, Node 22.21.0, npm 11.14.1, Docker 28.5.1, Compose 2.40.3. Backend dependencies installed from reviewed pinned requirements into `/tmp/ofc-hardening-venv`. Frontend `npm ci && npm run build`: PASS (Vite 6.4.3), audit reported 1 moderate and 3 high advisories.

Command: `PYTHONPATH=backend /tmp/ofc-hardening-venv/bin/python scripts/baseline.py`. FastAPI lifespan booted in TestClient with a fresh temporary store, synthetic SQLite and file, five stub LLM calls. Results: [baseline.json](baseline.json). This script is specific to the reviewed API and intentionally records its unsafe behavior; hardened regression tests replace it. No actual model quality claim.

Inventory: one API router; React reports/editor/sources/settings/about; process-local generation; SQLite application metadata; uploads, library DOCX, report exports, themes, style cache; SQLite/PostgreSQL/MySQL connectors; configurable OpenAI-compatible endpoints. Existing deterministic pipeline checks and Word/theme/export functionality retained as regression targets. No tracked tests or CI at reference.
