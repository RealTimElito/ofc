import sqlite3

import pytest
from app.services.db_connector import assert_readonly_sql
from app.services.evidence import validate_claims
from conftest import login


def test_upload_limits_and_cleanup(app_env, monkeypatch):
    from app.config import get_settings

    c, path = app_env
    login(c, "author")
    get_settings().ofc_max_upload_bytes = 100
    for name, data in [
        ("huge.txt", b"x" * 101),
        ("bad.txt", b"\x00bad"),
        ("bad.json", b"{"),
        ("bad.docx", b"not word"),
        ("evil.svg", b"<svg/>"),
    ]:
        r = c.post("/api/files", files={"file": (name, data)})
        assert r.status_code in (400, 413, 415), r.text
        assert c.get("/api/files").json() == []
        assert list((path / "data" / "uploads").iterdir()) == []


def test_sqlite_readonly_bounded_and_no_secrets(app_env):
    c, path = app_env
    login(c)
    source = path / "sources" / "source.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute("create table results(metric text,value int,unit text,period text)")
        db.execute("insert into results values ('widgets',42,'count','2026-Q4')")
    conn = c.post(
        "/api/db/connections", json={"name": "test", "dialect": "sqlite", "dsn": str(source)}
    )
    assert conn.status_code == 200, conn.text
    assert str(source) not in conn.text
    q = c.post(
        "/api/db/queries",
        json={
            "connection_id": conn.json()["id"],
            "name": "results",
            "purpose": "results",
            "sql_text": "select * from results",
        },
    )
    assert q.status_code == 200, q.text
    data = c.post(f"/api/db/queries/{q.json()['id']}/preview")
    assert data.status_code == 200, data.text
    assert data.json()["rows"][0]["value"] == 42
    assert (
        c.post(
            "/api/db/connections",
            json={"name": "bad", "dialect": "sqlite", "dsn": str(path / "data/db/ofc.sqlite3")},
        ).status_code
        == 400
    )
    assert (
        c.post(
            "/api/llm/profiles",
            json={
                "name": "bad",
                "base_url": "https://unapproved.invalid/v1",
                "model": "x",
                "api_key": "SYNTHETIC_SECRET",
            },
        ).status_code
        == 400
    )
    with sqlite3.connect(source) as db:
        assert db.execute("select value from results").fetchone() == (42,)


@pytest.mark.parametrize(
    "sql",
    [
        "delete from t",
        "select 1; select 2",
        "select load_extension('evil')",
        "select * into stolen from t",
        "with x as (delete from t returning *) select * from x",
        "select pg_read_file('/secret')",
        "select * from t for update",
    ],
)
def test_query_policy(sql):
    with pytest.raises(ValueError):
        assert_readonly_sql(sql)


def test_safe_html_and_theme():
    from app.services.export_html import render_html_export

    html = render_html_export(
        "safe",
        '<script>alert(1)</script><img src="https://evil.invalid/x">\n\n[x](javascript:alert(1))\n\n|A|B|\n|-|-|\n|1|2|',
        theme={"body_font": "</style><script>bad()</script>", "header_logo": "../../secret"},
    )
    assert "<script" not in html and '<img src="https' not in html and "javascript:" not in html
    assert "<table>" in html and "Content-Security-Policy" in html


def test_claim_tuple_and_broken_citation():
    snap = {
        "digest": "fixture",
        "sources": [
            {
                "citation": "S1",
                "text": "widgets 42 count 2026-Q4",
                "values": {"metric": "widgets", "value": 42, "unit": "count", "period": "2026-Q4"},
            }
        ],
    }
    import hashlib
    import json

    snap.pop("digest")
    snap["digest"] = hashlib.sha256(json.dumps(snap, sort_keys=True).encode()).hexdigest()
    assert validate_claims("Widgets 42 count 2026-Q4 [S1]", snap)["ok"]
    for claim in [
        "Widgets 42 percent 2026-Q4 [S1]",
        "Widgets 42 count 2025-Q4 [S1]",
        "Widgets 42 count 2026-Q4 [S99]",
        "Revenue 42 count 2026-Q4 [S1]",
        "Widgets 999 count 2026-Q4 [S1]",
        "Widgets 42 count 2026-Q4",
    ]:
        assert not validate_claims(claim, snap)["ok"], claim


def test_frozen_query_snapshot_survives_source_change(app_env):
    c, path = app_env
    login(c)
    source = path / "sources/frozen.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute("create table results(metric text, value int, unit text, period text)")
        db.execute("insert into results values ('Widgets',42,'count','2026-Q4')")
    conn = c.post(
        "/api/db/connections", json={"name": "frozen", "dialect": "sqlite", "dsn": str(source)}
    ).json()
    query = c.post(
        "/api/db/queries",
        json={
            "connection_id": conn["id"],
            "name": "frozen",
            "purpose": "results",
            "sql_text": "select * from results",
        },
    ).json()
    report = c.post(
        "/api/reports",
        json={"title": "Frozen results", "query_ids": [query["id"]], "use_all_examples": False},
    ).json()
    result = c.post(f"/api/reports/{report['id']}/snapshot", json={"version": report["version"]})
    assert result.status_code == 200, result.text
    with sqlite3.connect(source) as db:
        db.execute("update results set value=999")
    evidence = c.get(f"/api/reports/{report['id']}/evidence").json()
    assert evidence["snapshot"]["sources"][0]["values"]["value"] == 42
    assert c.post(f"/api/db/queries/{query['id']}/preview").json()["rows"][0]["value"] == 999


def test_publication_rejects_active_markdown_and_tampered_snapshot():
    import hashlib
    import json

    snap = {"sources": [], "bindings": [], "errors": [], "pack": {}}
    snap["digest"] = hashlib.sha256(json.dumps(snap, sort_keys=True).encode()).hexdigest()
    assert validate_claims("Qualitative prose for human review.", snap)["ok"]
    for body in (
        '<b onclick="alert(1)">text</b>',
        "![remote][ref]\n[ref]: https://example.invalid/x",
        "[bad](javascript:alert(1))",
    ):
        assert not validate_claims(body, snap)["ok"]
    snap["errors"] = ["tampered"]
    assert any(i["code"] == "snapshot_integrity" for i in validate_claims("Text", snap)["issues"])


def test_model_unavailable_still_reports_deterministic_checks(app_env):
    from test_publication_jobs import create_report

    c, _ = app_env
    login(c, "author")
    report = create_report(c)
    report = c.post(
        f"/api/reports/{report['id']}/snapshot", json={"version": report["version"]}
    ).json()
    report = c.patch(
        f"/api/reports/{report['id']}",
        json={"version": report["version"], "body_md": "Widgets 999 count in 2026-Q4. [S1]"},
    ).json()
    result = c.post(f"/api/reports/{report['id']}/check")
    assert result.status_code == 200, result.text
    assert "deterministic" in result.text.lower()
    assert "llm" in result.text.lower() and "unavailable" in result.text.lower()
