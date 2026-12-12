import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

# Collection must never import against the operator's .env or database.
ROOT = Path(tempfile.mkdtemp(prefix="ofc-tests-"))
os.environ.update(
    OFC_DATA_DIR=str(ROOT / "initial"),
    OFC_COOKIE_SECURE="false",
    OFC_SECRET_KEY="synthetic-key-for-disposable-tests-only",
    LLM_BASE_URL="http://127.0.0.1:9/v1",
    OFC_ALLOWED_LLM_URLS="http://127.0.0.1:9/v1",
)


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import session

    monkeypatch.setenv("OFC_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OFC_SQLITE_ROOTS", str(tmp_path / "sources"))
    (tmp_path / "sources").mkdir()
    get_settings.cache_clear()
    if session._engine:
        session._engine.dispose()
    session._engine = None
    session._SessionLocal = None
    from app.manage import migrate

    migrate()
    from app.auth import hasher
    from app.models import Membership, Project, User

    with Session(session.get_engine()) as db:
        db.add_all(
            [
                Project(id=2, name="Alpha"),
                Project(id=3, name="Beta"),
                User(
                    id=1,
                    username="admin",
                    password_hash=hasher.hash("synthetic-password-admin"),
                    admin=True,
                ),
                User(
                    id=2, username="author", password_hash=hasher.hash("synthetic-password-author")
                ),
                User(
                    id=3,
                    username="reviewer",
                    password_hash=hasher.hash("synthetic-password-reviewer"),
                ),
                User(
                    id=4,
                    username="outsider",
                    password_hash=hasher.hash("synthetic-password-outsider"),
                ),
            ]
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
    from app.main import create_app

    with TestClient(create_app()) as client:
        yield client, tmp_path
    session._engine.dispose()
    session._engine = None


def login(client, user="admin", project=2):
    client.cookies.clear()
    client.headers.pop("x-csrf-token", None)
    r = client.post(
        "/api/auth/login", json={"username": user, "password": "synthetic-password-" + user}
    )
    assert r.status_code == 200, r.text
    client.headers["x-csrf-token"] = client.cookies["ofc_csrf"]
    assert client.post(f"/api/auth/project/{project}").status_code == 200
    return client
