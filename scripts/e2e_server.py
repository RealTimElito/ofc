"""Disposable browser fixture with a labeled in-process model stub."""

import os
import tempfile
from pathlib import Path

root = Path(tempfile.mkdtemp(prefix="ofc-browser-"))
os.environ.update(
    OFC_DATA_DIR=str(root),
    OFC_COOKIE_SECURE="false",
    OFC_SECRET_KEY="synthetic-browser-only-secret-key",
    LLM_BASE_URL="http://127.0.0.1:9/v1",
    OFC_ALLOWED_LLM_URLS="http://127.0.0.1:9/v1",
    OFC_CORS_ORIGINS="http://127.0.0.1:28182",
)
from app.manage import migrate

migrate()
from app.auth import hasher
from app.db.session import get_engine
from app.models import Membership, Project, User
from sqlalchemy.orm import Session

with Session(get_engine()) as db:
    db.add_all([Project(id=2, name="Alpha"), Project(id=3, name="Beta")])
    db.add_all(
        User(
            id=i,
            username=name,
            password_hash=hasher.hash("synthetic-password-" + name),
            admin=name == "admin",
        )
        for i, name in enumerate(("admin", "author", "reviewer", "outsider"), 1)
    )
    db.commit()
    db.add_all(
        [
            Membership(user_id=2, project_id=2, role="author"),
            Membership(user_id=3, project_id=2, role="reviewer"),
            Membership(user_id=4, project_id=3, role="author"),
        ]
    )
    db.commit()
from app.main import app
from app.services.llm import LlmClient


async def stub(self, prompt, **kwargs):
    return "## Key results\n\nWidgets 42 count in 2026-Q4. [S1]"


async def ping(self):
    return {"ok": True, "status_code": 200, "model_count": 1, "body_preview": ""}


LlmClient.chat = stub
LlmClient.ping = ping
from fastapi.testclient import TestClient

with TestClient(app) as c:
    for user in ("author", "outsider"):
        c.cookies.clear()
        c.headers.pop("x-csrf-token", None)
        assert (
            c.post(
                "/api/auth/login", json={"username": user, "password": "synthetic-password-" + user}
            ).status_code
            == 200
        )
        c.headers["x-csrf-token"] = c.cookies["ofc_csrf"]
        data = (
            b"Widgets 42 count in 2026-Q4."
            if user == "author"
            else b"BETA_SENTINEL confidential synthetic"
        )
        fid = c.post("/api/files", files={"file": ("same.txt", data)}).json()["id"]
        r = c.post(
            "/api/reports",
            json={
                "title": "Alpha synthetic" if user == "author" else "BETA_SENTINEL",
                "file_ids": [fid],
                "use_all_examples": False,
            },
        ).json()
        if user == "author":
            rid = r["id"]
            r = c.post(f"/api/reports/{rid}/snapshot", json={"version": r["version"]}).json()
            assert (
                c.patch(
                    f"/api/reports/{rid}",
                    json={
                        "version": r["version"],
                        "body_md": "## Key results\n\nWidgets 42 count in 2026-Q4. [S1]",
                    },
                ).status_code
                == 200
            )
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=28181, access_log=False)
