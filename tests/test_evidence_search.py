"""Retrieval must not bypass frozen provenance or editorial authorization."""

import hashlib
import json
from unittest.mock import patch

import pytest
from app.db.session import get_engine
from app.models import Approval, ReportRevision, SourceShare, UploadedFile
from app.services.evidence_search import KeywordIndex
from conftest import login
from sqlalchemy import select, text
from sqlalchemy.orm import Session


def frozen_report(c):
    upload = c.post(
        "/api/files",
        files={
            "file": (
                "frozen.txt",
                b"Widgets 42 count in 2026-Q4.\nNeighbor original.\nOther period: Widgets 21 count in 2026-Q3.\n<script>alert(1)</script>",
                "text/plain",
            )
        },
    ).json()
    r = c.post(
        "/api/reports",
        json={"title": "Frozen synthetic", "file_ids": [upload["id"]], "use_all_examples": False},
    ).json()
    r = c.post(f"/api/reports/{r['id']}/snapshot", json={"version": r["version"]}).json()
    r = c.patch(
        f"/api/reports/{r['id']}",
        json={
            "version": r["version"],
            "body_md": "## Key results\n\nWidgets 42 count in 2026-Q4. [S1]\n\nUnsupported prose remains.",
        },
    ).json()
    return r, upload


def url(r):
    return f"/api/reports/{r['id']}/revisions/{r['current_revision_id']}/evidence"


def disable_immutability_for_corruption_fixture():
    # Only the disposable app_env database; model physical storage corruption.
    with get_engine().begin() as conn:
        conn.execute(text("DROP TRIGGER immutable_report_revisions_update"))


def rewrite_snapshot(r, edit):
    disable_immutability_for_corruption_fixture()
    # Simulate damaged/restored storage, not a supported application write.
    with Session(get_engine()) as db:
        rev = db.get(ReportRevision, r["current_revision_id"])
        snap = json.loads(rev.snapshot_json)
        edit(snap)
        snap["digest"] = hashlib.sha256(
            json.dumps({k: v for k, v in snap.items() if k != "digest"}, sort_keys=True).encode()
        ).hexdigest()
        rev.snapshot_json = json.dumps(snap)
        vals = {
            k: getattr(rev, k)
            for k in ("title", "body_md", "theme_json", "snapshot_json", "config_json")
        }
        rev.digest = hashlib.sha256(json.dumps(vals, sort_keys=True).encode()).hexdigest()
        db.commit()


def test_exact_old_revision_lookup_search_and_no_mutation(app_env, caplog):
    c, _ = app_env
    login(c, "author")
    r, upload = frozen_report(c)
    old = url(r)
    with Session(get_engine()) as db:
        path = db.get(UploadedFile, upload["id"]).stored_path
    from pathlib import Path

    Path(path).write_text("LIVE_CHANGED_MUST_NOT_BE_SEARCHED")
    newer = c.patch(
        f"/api/reports/{r['id']}",
        json={"version": r["version"], "body_md": "Different draft 999 [S2]"},
    ).json()
    before = c.get(f"/api/reports/{r['id']}").json()
    login(c, "reviewer")
    with (
        patch("app.services.evidence.run_query", side_effect=AssertionError("live SQL")),
        patch("app.services.evidence.read_upload_text", side_effect=AssertionError("live file")),
    ):
        direct = c.get(old, params={"citation": "S1"})
        assert direct.status_code == 200, direct.text
        d = direct.json()
        assert d["revision"]["id"] == r["current_revision_id"]
        assert d["body_md"].endswith("Unsupported prose remains.")
        assert d["candidates"][0]["text"] == "Widgets 42 count in 2026-Q4."
        assert d["candidates"][0]["context"][0]["text"] == "Neighbor original."
        assert d["candidates"][0]["score"] is None
        with caplog.at_level("INFO"):
            search = c.post(old + "/search", json={"query": "Widgets 42", "mode": "keyword"})
        assert search.status_code == 200, search.text
        assert search.json()["candidates"][0]["citation"] == "S1"
        assert "Widgets 42" not in caplog.text
        assert (
            c.post(old + "/search", json={"query": "LIVE_CHANGED_MUST_NOT_BE_SEARCHED"}).json()[
                "candidates"
            ]
            == []
        )
    assert c.get(f"/api/reports/{r['id']}").json() == before
    assert c.get(f"/api/reports/{r['id']}/export.md").status_code == 409
    assert newer["version"] == r["version"] + 1
    with Session(get_engine()) as db:
        assert db.scalar(select(Approval)) is None
    login(c, "outsider", 3)
    assert c.get(old, params={"citation": "S1"}).status_code == 404
    assert c.post(old + "/search", json={"query": "Widgets"}).status_code == 404


def test_wrong_revision_revoked_sources_and_no_cached_grants(app_env):
    c, _ = app_env
    login(c, "author")
    r, upload = frozen_report(c)
    other, _ = frozen_report(c)
    wrong = url(r).replace(
        f"/revisions/{r['current_revision_id']}/", f"/revisions/{other['current_revision_id']}/"
    )
    assert c.get(wrong).status_code == 404
    assert c.get(url(r), params={"citation": "S999"}).status_code == 404
    assert c.get(url(r), params={"citation": "S1<script>"}).status_code == 422
    assert c.get(url(r), params={"citation": "S1"}).status_code == 200
    # Move source to other project with an explicit share, then revoke that share.
    with Session(get_engine()) as db:
        row = db.get(UploadedFile, upload["id"])
        row.workspace_id = 3
        share = SourceShare(kind="uploaded_files", object_id=row.id, project_id=2)
        db.add(share)
        db.commit()
        sid = share.id
    assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 200
    with Session(get_engine()) as db:
        db.delete(db.get(SourceShare, sid))
        db.commit()
    assert c.get(url(r), params={"citation": "S1"}).status_code == 403
    assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 403


def test_digest_missing_snapshot_input_limits_and_disabled_mode(app_env):
    c, _ = app_env
    login(c, "author")
    r, _ = frozen_report(c)
    for data in (
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 1001},
        {"query": "x", "mode": "global"},
    ):
        assert c.post(url(r) + "/search", json=data).status_code == 422
    h = c.post(url(r) + "/search", json={"query": "Widgets", "mode": "hybrid"}).json()
    assert h["mode"] == "unavailable" and not h["candidates"] and not h["hybrid_available"]
    assert c.post(url(r) + "/search", json={"query": "Widgets"}).json()["candidates"]
    from app.services.evidence_search import SEARCH_SLOTS

    with SEARCH_SLOTS, SEARCH_SLOTS:
        assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 429
        assert c.get(url(r), params={"citation": "S1"}).status_code == 429
    disable_immutability_for_corruption_fixture()
    with Session(get_engine()) as db:
        rev = db.get(ReportRevision, r["current_revision_id"])
        rev.snapshot_json = rev.snapshot_json.replace("Widgets", "Tampered")
        db.commit()
    assert c.get(url(r)).status_code == 409
    with Session(get_engine()) as db:
        rev = db.get(ReportRevision, r["current_revision_id"])
        rev.snapshot_json = "{}"
        db.commit()
    assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 409


@pytest.mark.parametrize("bad", ["unbound", "duplicate", "page", "huge"])
def test_factual_source_contract_and_budgets(app_env, bad):
    c, _ = app_env
    login(c, "author")
    r, _ = frozen_report(c)

    def edit(s):
        if bad == "unbound":
            s["sources"][0]["id"] = 9999
        elif bad == "duplicate":
            s["sources"].append(s["sources"][0])
        elif bad == "page":
            s["sources"][0]["locator"] = "page:1"
        else:
            s["sources"][0]["text"] = "x" * 65537

    rewrite_snapshot(r, edit)
    assert c.get(url(r)).status_code == (413 if bad == "huge" else 409)


def test_keyword_order_and_sql_shape():
    sources = [
        {
            "kind": "query",
            "id": 2,
            "locator": "row:2",
            "citation": "S2",
            "text": "revenue 12 EUR Q2",
        },
        {
            "kind": "query",
            "id": 2,
            "locator": "row:1",
            "citation": "S1",
            "text": "revenue 12 EUR Q1",
        },
        {
            "kind": "file",
            "id": 9,
            "locator": "line:1",
            "citation": "S3",
            "text": "No revenue recorded",
        },
    ]
    index = KeywordIndex(sources)
    assert index.rank("12 Q2")[0][0]["citation"] == "S2"
    assert index.rank("12")[0][0]["citation"] == "S1"
    assert index.rank("absenttoken") == []
    assert not any(s[0]["citation"] == "S3" for s in index.rank("12"))


def test_frozen_sql_rows_not_live_or_style_queries(app_env):
    import sqlite3

    c, path = app_env
    login(c)
    source = path / "sources" / "rows.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute("create table results(metric text, value integer, unit text, period text)")
        db.execute("insert into results values ('defects',12,'count','Q2')")
    connection = c.post(
        "/api/db/connections", json={"name": "rows", "dialect": "sqlite", "dsn": str(source)}
    ).json()
    queries = [
        c.post(
            "/api/db/queries",
            json={
                "name": purpose,
                "connection_id": connection["id"],
                "purpose": purpose,
                "sql_text": "select * from results",
            },
        ).json()
        for purpose in ("results", "examples")
    ]
    r = c.post(
        "/api/reports",
        json={
            "title": "Frozen rows",
            "query_ids": [q["id"] for q in queries],
            "use_all_examples": False,
        },
    ).json()
    r = c.post(f"/api/reports/{r['id']}/snapshot", json={"version": r["version"]}).json()
    source.unlink()
    with patch(
        "app.services.evidence.run_query", side_effect=AssertionError("live query forbidden")
    ):
        direct = c.get(url(r), params={"citation": "S1"}).json()["candidates"][0]
        assert direct["source_id"] == queries[0]["id"]
        assert direct["locator"] == "row:1"
        assert direct["columns"] == ["metric", "value", "unit", "period"]
        assert direct["values"] == {
            "metric": "defects",
            "value": 12,
            "unit": "count",
            "period": "Q2",
        }
        assert len(c.post(url(r) + "/search", json={"query": "defects"}).json()["candidates"]) == 1
    assert c.get(url(r), params={"citation": "S2"}).status_code == 404


def test_pathological_validation_is_bounded_before_work(app_env):
    c, _ = app_env
    login(c, "author")
    r, _ = frozen_report(c)
    r = c.patch(
        f"/api/reports/{r['id']}", json={"version": r["version"], "body_md": "42 [S1] " * 4000}
    ).json()
    with patch(
        "app.services.evidence_search.validate_claims",
        side_effect=AssertionError("unbounded validation"),
    ):
        assert c.get(url(r)).status_code == 413
        assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 413


def test_revision_change_and_revocation_during_ranking_withheld(app_env):
    c, _ = app_env
    login(c, "author")
    r, upload = frozen_report(c)

    def revoke(*args):
        with Session(get_engine()) as db:
            db.get(UploadedFile, upload["id"]).workspace_id = 3
            db.commit()
        return []

    with (
        patch.object(KeywordIndex, "rank", side_effect=revoke),
        patch("app.services.evidence_hybrid.evict_revision") as evict,
    ):
        assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 403
        evict.assert_called_with(r["current_revision_id"], 2)
    with Session(get_engine()) as db:
        db.get(UploadedFile, upload["id"]).workspace_id = 2
        db.commit()
    disable_immutability_for_corruption_fixture()

    def mutate(*args):
        with Session(get_engine()) as db:
            rev = db.get(ReportRevision, r["current_revision_id"])
            rev.body_md = "Changed but self-consistent stored revision"
            values = {
                k: getattr(rev, k)
                for k in ("title", "body_md", "theme_json", "snapshot_json", "config_json")
            }
            rev.digest = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
            db.commit()
        return []

    with patch.object(KeywordIndex, "rank", side_effect=mutate):
        assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 409


def test_search_requires_session_and_csrf(app_env):
    c, _ = app_env
    login(c, "author")
    r, _ = frozen_report(c)
    c.headers.pop("x-csrf-token")
    assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 403
    c.cookies.clear()
    assert c.post(url(r) + "/search", json={"query": "Widgets"}).status_code == 401


def test_outsider_denial_cannot_evict_other_workspace_cache(app_env):
    from app.services import evidence_hybrid as h

    c, _ = app_env
    login(c, "author")
    r, upload = frozen_report(c)
    key = (2, r["current_revision_id"], "digest", "ranking", "encoder")
    with h._LOCK:
        h._CACHE[key] = (h.time.monotonic(), (), ())
    try:
        login(c, "outsider", 3)
        assert c.get(url(r)).status_code == 404
        assert key in h._CACHE
        with Session(get_engine()) as db:
            db.get(UploadedFile, upload["id"]).workspace_id = 3
            db.commit()
        login(c, "author")
        assert c.get(url(r)).status_code == 403
        assert key not in h._CACHE
    finally:
        h.evict_all()
