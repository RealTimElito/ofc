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
