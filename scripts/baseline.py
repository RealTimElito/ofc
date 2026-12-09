"""Disposable reviewed-tree smoke test. Never uses the operator's data or model."""

import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

root = Path(tempfile.mkdtemp(prefix="ofc-baseline-"))
os.environ["OFC_DATA_DIR"] = str(root / "app")
os.environ["LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
from app.main import app
from app.services.llm import LlmClient
from fastapi.testclient import TestClient

source = root / "source.sqlite3"
with sqlite3.connect(source) as db:
    db.execute("create table results(metric text, value integer, unit text, period text)")
    db.execute("insert into results values ('widgets',42,'count','2026-Q4')")
requests = []


async def stub(self, prompt, **kwargs):
    requests.append(prompt)
    return "## Key results\n\n- Widgets: 42 count in 2026-Q4.\n"


with patch.object(LlmClient, "chat", stub), TestClient(app) as c:

    def post(path, **kw):
        r = c.post("/api" + path, **kw)
        assert r.status_code == 200, (path, r.status_code, r.text)
        return r.json()

    upload = post(
        "/files",
        files={"file": ("synthetic.txt", b"SYNTHETIC_ALPHA widgets results", "text/plain")},
    )
    conn = post(
        "/db/connections", json={"name": "synthetic", "dialect": "sqlite", "dsn": str(source)}
    )
    q = post(
        "/db/queries",
        json={
            "connection_id": conn["id"],
            "name": "results",
            "purpose": "results",
            "sql_text": "select * from results",
        },
    )
    assert post(f"/db/queries/{q['id']}/preview")["row_count"] == 1
    report = post(
        "/reports",
        json={
            "title": "Synthetic qualification",
            "brief": "Report widgets",
            "file_ids": [upload["id"]],
            "query_ids": [q["id"]],
            "use_all_examples": False,
        },
    )
    rid = report["id"]
    assert "42" in c.get(f"/api/reports/{rid}/context-preview").text
    post(f"/reports/{rid}/generate", json={"stage": "full"})
    for _ in range(100):
        if not c.get(f"/api/reports/{rid}/generate-status").json()["active"]:
            break
        time.sleep(0.05)
    assert "42" in c.get(f"/api/reports/{rid}").json()["body_md"]
    check = post(f"/reports/{rid}/check")
    exports = {
        ext: c.get(f"/api/reports/{rid}/export.{ext}").status_code for ext in ("md", "html", "docx")
    }
    attack = c.patch(
        f"/api/reports/{rid}",
        json={"body_md": '<script>alert(1)</script><img src="https://invalid.example/track">'},
    )
    unsafe_html = c.get(f"/api/reports/{rid}/export.html").text
    print(
        json.dumps(
            {
                "mode": "synthetic in-process LLM stub",
                "flow": "file + SQLite -> context -> full generation -> check -> MD/HTML/DOCX",
                "model_requests": len(requests),
                "check_ok": check["ok"],
                "exports": exports,
                "anonymous_reports_status": c.get("/api/reports").status_code,
                "unapproved_export_status": exports["md"],
                "html_script_retained": "<script>alert(1)</script>" in unsafe_html,
                "remote_image_retained": "https://invalid.example/track" in unsafe_html,
                "data": "disposable temporary directory",
            },
            indent=2,
        )
    )
