from conftest import login


def test_sessions_and_project_isolation(app_env):
    c, _ = app_env
    assert c.get("/api/reports").status_code == 401
    login(c, "author")
    a = c.post(
        "/api/documents", json={"title": "same.txt", "body_md": "ALPHA_SENTINEL", "role": "context"}
    )
    assert a.status_code == 200, a.text
    did = a.json()["id"]
    report = c.post("/api/reports", json={"title": "Alpha", "use_all_examples": True})
    assert report.status_code == 200, report.text
    login(c, "outsider", 3)
    assert c.get("/api/documents").json() == []
    assert c.get(f"/api/reports/{report.json()['id']}").status_code == 404
    assert c.patch(f"/api/documents/{did}?role=both").status_code == 404
    login(c, "reviewer")
    assert c.post("/api/reports", json={"title": "denied"}).status_code == 403
    assert c.post("/api/db/connections", json={}).status_code == 403
    login(c, "admin")
    assert c.delete("/api/admin/projects/2/members/2").status_code == 200
    login(c, "reviewer")
    c.headers.pop("x-csrf-token")
    assert c.post("/api/auth/logout").status_code == 403


def test_explicit_readonly_share(app_env):
    c, _ = app_env
    login(c)
    doc = c.post("/api/documents", json={"title": "shared", "body_md": "ALPHA_SHARE"}).json()
    r = c.post(
        "/api/admin/shares", json={"kind": "documents", "object_id": doc["id"], "project_id": 3}
    )
    assert r.status_code == 200, r.text
    share = r.json()["id"]
    login(c, "outsider", 3)
    assert c.get("/api/documents").json()[0]["body_md"] == "ALPHA_SHARE"
    assert c.patch(f"/api/documents/{doc['id']}?role=both").status_code == 403
    login(c)
    assert c.delete(f"/api/admin/shares/{share}").status_code == 200
    login(c, "outsider", 3)
    assert c.get("/api/documents").json() == []
