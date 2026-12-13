from app.db.session import get_engine
from app.models import BrowserSession
from conftest import login
from sqlalchemy import select
from sqlalchemy.orm import Session


def test_nested_ids_and_context_sentinels(app_env):
    c, _ = app_env
    login(c, "outsider", 3)
    foreign = c.post(
        "/api/files",
        files={
            "file": (
                "same.txt",
                b"BETA_SENTINEL only Beta sees this.\n## Summary\nSynthetic example details for this isolated project. More text to pass the example eligibility threshold.",
            )
        },
        data={"role": "example"},
    ).json()
    login(c, "author")
    c.post(
        "/api/files",
        files={
            "file": (
                "same.txt",
                b"ALPHA_SENTINEL only Alpha sees this.\n## Summary\nSynthetic example details for this isolated project. More text to pass the example eligibility threshold.",
            )
        },
        data={"role": "example"},
    ).json()
    report = c.post("/api/reports", json={"title": "Alpha", "use_all_examples": True}).json()
    for key in ("file_ids", "example_file_ids"):
        response = c.patch(
            f"/api/reports/{report['id']}",
            json={"version": report["version"], key: [foreign["id"]]},
        )
        assert response.status_code == 404, response.text
    preview = c.get(f"/api/reports/{report['id']}/context-preview")
    assert "ALPHA_SENTINEL" in preview.text and "BETA_SENTINEL" not in preview.text
    assert (
        c.post(
            f"/api/reports/{report['id']}/theme/import",
            json={"source": "file", "source_id": foreign["id"], "version": report["version"]},
        ).status_code
        == 404
    )


def test_revoked_membership_session_and_throttle(app_env):
    c, _ = app_env
    login(c, "author")
    cookie = c.cookies.get("ofc_session")
    login(c)
    c.delete("/api/admin/projects/2/members/2")
    c.cookies.set("ofc_session", cookie)
    assert c.get("/api/reports").status_code in (401, 403)
    c.cookies.clear()
    for _ in range(5):
        assert (
            c.post("/api/auth/login", json={"username": "author", "password": "wrong"}).status_code
            == 401
        )
    assert (
        c.post("/api/auth/login", json={"username": "author", "password": "wrong"}).status_code
        == 429
    )


def test_expired_session_and_secret_policy(app_env):
    c, _ = app_env
    login(c, "author")
    with Session(get_engine()) as db:
        session = db.scalar(select(BrowserSession))
        session.expires = 0
        db.commit()
    assert c.get("/api/reports").status_code == 401
    assert (
        c.post(
            "/api/auth/login",
            headers={"Origin": "https://unapproved.invalid"},
            json={"username": "author", "password": "synthetic-password-author"},
        ).status_code
        == 403
    )


def test_share_revocation_withholds_snapshot_and_exports(app_env):
    c, _ = app_env
    login(c)
    fid = c.post(
        "/api/files", files={"file": ("shared.txt", b"Widgets 42 count in 2026-Q4.")}
    ).json()["id"]
    sid = c.post(
        "/api/admin/shares", json={"kind": "uploaded_files", "object_id": fid, "project_id": 3}
    ).json()["id"]
    login(c, "outsider", 3)
    report = c.post(
        "/api/reports",
        json={"title": "Shared report", "file_ids": [fid], "use_all_examples": False},
    ).json()
    r = c.post(f"/api/reports/{report['id']}/snapshot", json={"version": report["version"]})
    assert r.status_code == 200, r.text
    login(c)
    assert c.delete(f"/api/admin/shares/{sid}").status_code == 200
    login(c, "outsider", 3)
    for suffix in (
        "",
        "/evidence",
        "/context-preview",
        "/export.md",
        "/export.html",
        "/export.docx",
    ):
        assert c.get(f"/api/reports/{report['id']}" + suffix).status_code == 403, suffix


def test_model_prompts_and_style_cache_remain_project_scoped(app_env):
    from unittest.mock import patch

    from app.services.llm import LlmClient
    from test_publication_jobs import wait_job

    c, path = app_env
    for user, project, sentinel in [
        ("outsider", 3, "BETA_SENTINEL"),
        ("author", 2, "ALPHA_SENTINEL"),
    ]:
        login(c, user, project)
        content = (
            sentinel
            + "\n## Overview\nUse clear headings and complete paragraphs with concrete evidence. This synthetic example supplies layout and tone only and is deliberately long enough to qualify as a style reference."
        ).encode()
        assert (
            c.post(
                "/api/files", files={"file": ("identical.txt", content)}, data={"role": "example"}
            ).status_code
            == 200
        )
    report = c.post("/api/reports", json={"title": "Alpha style", "use_all_examples": True}).json()
    captured = []

    async def record(self, prompt, **kwargs):
        captured.append(prompt)
        return "Use clear headings, short sentences, and a concise concluding paragraph. Keep numerical claims tied to source evidence."

    with patch.object(LlmClient, "chat", record):
        assert (
            c.post(
                f"/api/reports/{report['id']}/generate", json={"stage": "style_notes"}
            ).status_code
            == 200
        )
        wait_job(c, report["id"])
    assert captured and any("ALPHA_SENTINEL" in prompt for prompt in captured)
    assert all("BETA_SENTINEL" not in prompt for prompt in captured)
    cached = list((path / "data/style_cache/project_2").rglob("*.json"))
    assert cached
    assert all("BETA_SENTINEL" not in item.read_text() for item in cached)


def test_shared_archive_rechecks_transitive_sources(app_env):
    from test_publication_jobs import create_report

    c, _ = app_env
    login(c, "author")
    report = create_report(c)
    rid = report["id"]
    fid = report["file_ids"][0]
    report = c.post(f"/api/reports/{rid}/snapshot", json={"version": report["version"]}).json()
    report = c.patch(
        f"/api/reports/{rid}",
        json={"version": report["version"], "body_md": "Widgets 42 count in 2026-Q4. [S1]"},
    ).json()
    assert (
        c.post(f"/api/reports/{rid}/review", json={"version": report["version"]}).status_code == 200
    )
    login(c, "reviewer")
    assert (
        c.post(
            f"/api/reports/{rid}/approve",
            json={"version": report["version"], "resolution": "Verified synthetic evidence."},
        ).status_code
        == 200
    )
    login(c, "author")
    did = c.post(f"/api/reports/{rid}/publish", json={"version": report["version"]}).json()[
        "document_id"
    ]
    login(c)
    grant = c.post(
        "/api/admin/shares", json={"kind": "uploaded_files", "object_id": fid, "project_id": 3}
    ).json()["id"]
    assert (
        c.post(
            "/api/admin/shares", json={"kind": "documents", "object_id": did, "project_id": 3}
        ).status_code
        == 200
    )
    login(c, "outsider", 3)
    response = c.get("/api/documents")
    assert response.status_code == 200, response.text
    assert any(d["id"] == did for d in response.json())
    dependent = c.post(
        "/api/reports",
        json={
            "title": "Shared archive dependent",
            "document_ids": [did],
            "use_all_examples": False,
        },
    ).json()
    assert (
        c.post(
            f"/api/reports/{dependent['id']}/snapshot", json={"version": dependent["version"]}
        ).status_code
        == 200
    )
    dependent = c.get(f"/api/reports/{dependent['id']}").json()
    revision_path = (
        f"/api/reports/{dependent['id']}/revisions/{dependent['current_revision_id']}/evidence"
    )
    assert c.get(revision_path).status_code == 200
    assert c.post(revision_path + "/search", json={"query": "Widgets"}).json()["candidates"] == []
    login(c)
    assert c.delete(f"/api/admin/shares/{grant}").status_code == 200
    login(c, "outsider", 3)
    assert c.get("/api/documents").status_code == 403
    assert c.get(f"/api/reports/{dependent['id']}/evidence").status_code == 403
    assert c.get(revision_path).status_code == 403
    assert c.post(revision_path + "/search", json={"query": "Widgets"}).status_code == 403
