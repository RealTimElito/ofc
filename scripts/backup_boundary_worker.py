"""Container-side synthetic fixture, lock trace, and recovery verification.

Invoked by backup_concurrency_trial.py. No production paths or model calls.
"""

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

sys.path.insert(0, "/app")


def seed():
    from app.auth import hasher
    from app.config import get_settings
    from app.db.session import get_engine
    from app.manage import migrate
    from app.models import Document, Membership, Project, UploadedFile, User
    from sqlalchemy import insert
    from sqlalchemy.orm import Session

    settings = get_settings()
    assert not settings.db_path.exists(), "Only a new disposable fixture is accepted"
    migrate()
    block = os.urandom(1024**2)
    for i in range(1280):
        path = settings.themes_dir / f"synthetic-{i:04}.bin"
        with path.open("xb") as out:
            path.chmod(0o600)
            for _ in range(16):
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
    body = ("SYNTHETIC capacity content.\n" * 2600)[:65536]
    with Session(get_engine()) as db:
        for batch in range(128):
            db.execute(
                insert(Document),
                [
                    dict(
                        title=f"Synthetic {batch * 64 + i}",
                        filename="capacity.md",
                        format="text",
                        body_md=body,
                        role="context",
                        workspace_id=1,
                    )
                    for i in range(64)
                ],
            )
            db.commit()
        db.add(Project(id=2, name="Synthetic backup boundary"))
        password = hasher.hash("synthetic-editor-password")
        for i in range(5):
            db.add(User(id=10 + i, username=f"editor{i}", password_hash=password))
        db.commit()
        for i in range(5):
            db.add(Membership(user_id=10 + i, project_id=2, role="author"))
        path = settings.uploads_dir / "evidence.txt"
        path.write_text("SYNTHETIC immutable reference: widgets 42.\n")
        path.chmod(0o600)
        db.add(
            UploadedFile(
                workspace_id=2,
                original_name=path.name,
                stored_path=str(path),
                size_bytes=path.stat().st_size,
                role="context",
            )
        )
        db.commit()
    get_engine().dispose()
    files = [p for p in settings.ofc_data_dir.rglob("*") if p.is_file()]
    result = dict(
        bytes=sum(p.stat().st_size for p in files),
        files=len(files),
        allocated_bytes=sum(p.stat().st_blocks * 512 for p in files),
        database_bytes=settings.db_path.stat().st_size,
        documents=8192,
        binary_assets=1280,
        binary_bytes=20 * 1024**3,
        mix="Same 20 GiB binary themes and 8192 Markdown documents, plus five users and one referenced TXT",
    )
    shutil.copyfile(settings.db_path, "/trial/seed.sqlite3")
    Path("/trial/seed.sqlite3").chmod(0o600)
    Path("/trial/fixture.json").write_text(json.dumps(result, indent=2))
    key = Path("/trial/key")
    key.write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
    key.chmod(0o600)
    print(json.dumps(result), flush=True)


def traced_backup(destination, events):
    from app.operations import backup

    original = sqlite3.connect
    with open(events, "a", buffering=1) as log:

        def event(name):
            log.write(json.dumps({"event": name, "epoch": time.time()}) + "\n")
            log.flush()

        class Connection(sqlite3.Connection):
            guarded = False

            def execute(self, sql, *args, **kwargs):
                if sql == "BEGIN IMMEDIATE":
                    event("writer_lock_requested")
                result = super().execute(sql, *args, **kwargs)
                if sql == "BEGIN IMMEDIATE":
                    self.guarded = True
                    event("writer_lock_acquired")
                return result

            def rollback(self):
                result = super().rollback()
                if self.guarded:
                    event("writer_lock_released")
                    self.guarded = False
                return result

        sqlite3.connect = lambda *a, **k: original(*a, **(k | {"factory": Connection}))
        event("backup_started")
        result = backup(destination, "/trial/key")
        event("backup_completed")
        print(json.dumps(result), flush=True)


def verify(root, ledger_path, snapshot=None):
    """Independent database checks, including every HTTP-acknowledged revision/audit.

    Restore separately authenticates every file against the snapshot manifest.
    We also verify revision digests and report pointers, and compare the complete
    recovered audit prefix with the live database (no selective omissions).
    """
    ledger = json.loads(Path(ledger_path).read_text())
    acknowledged = [r for r in ledger if r.get("status") == 200 and r["kind"] == "save"]
    root = Path(root)
    with closing(sqlite3.connect(root / "db/ofc.sqlite3")) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        revisions = {r["id"]: dict(r) for r in db.execute("SELECT * FROM report_revisions")}
        audit = [tuple(r) for r in db.execute("SELECT * FROM audit_events ORDER BY id")]
        revision_audit = {
            r[0]
            for r in db.execute(
                "SELECT object_ref FROM audit_events WHERE action='revision_created' AND decision='allow'"
            )
        }
        http_audit = {
            r[0]
            for r in db.execute(
                "SELECT correlation_id FROM audit_events WHERE action='PATCH /reports/{report_id}' AND decision='200'"
            )
        }
        for revision in revisions.values():
            values = {
                k: revision[k]
                for k in ("title", "body_md", "theme_json", "snapshot_json", "config_json")
            }
            assert (
                hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
                == revision["digest"]
            )
            assert f"report:{revision['report_id']}/revision:{revision['id']}" in revision_audit
        for report in db.execute("SELECT * FROM report_projects"):
            current = revisions[report["current_revision_id"]]
            assert current["number"] == report["version"]
            assert current["body_md"] == report["body_md"]
        present = []
        excluded = []
        boundary = []
        for row in acknowledged:
            revision = revisions.get(row["revision_id"])
            if snapshot is None or row["end_epoch"] <= snapshot:
                assert revision is not None, ("acknowledged revision missing", row)
                assert row["correlation_id"] in http_audit, ("acknowledged HTTP audit missing", row)
            if snapshot is not None and row["start_epoch"] > snapshot:
                assert revision is None, ("post-boundary edit in snapshot", row)
            if revision:
                assert row["marker"] in revision["body_md"]
                present.append(row)
            else:
                excluded.append(row)
            if snapshot and row["start_epoch"] <= snapshot < row["end_epoch"]:
                boundary.append({"marker": row["marker"], "included": revision is not None})
        paths = []
        for table, column in (("uploaded_files", "stored_path"), ("documents", "stored_docx_path")):
            for (value,) in db.execute(f"SELECT {column} FROM {table}"):
                if value:
                    path = Path(value)
                    assert path.is_relative_to(root) and path.is_file()
                    paths.append(str(path.relative_to(root)))
        fixture = json.loads(Path("/trial/fixture.json").read_text())
        document_count = db.execute("SELECT count(*) FROM documents").fetchone()[0]
        assert document_count == fixture["documents"]
        if snapshot is not None:
            with closing(sqlite3.connect("/data/db/ofc.sqlite3")) as live:
                last = audit[-1][0]
                assert (
                    audit
                    == live.execute(
                        "SELECT * FROM audit_events WHERE id<=? ORDER BY id", (last,)
                    ).fetchall()
                )
            assert db.execute("SELECT count(*) FROM browser_sessions").fetchone()[0] == 0
            assert all(p.stat().st_mode & 0o777 == 0o600 for p in root.rglob("*") if p.is_file())
        newest = max(present, key=lambda x: x["end_epoch"]) if present else None
        latest_revision = max(revisions.values(), key=lambda x: x["id"])
        latest_marker = latest_revision["body_md"].splitlines()[-1]
        latest_request = next((r for r in ledger if r.get("marker") == latest_marker), None)
        return dict(
            acknowledged_edits=len(acknowledged),
            recovered_acknowledged_edits=len(present),
            excluded_acknowledged_edits=len(excluded),
            revisions=len(revisions),
            audit_rows=len(audit),
            boundary_edits=boundary,
            newest_recovered_ack=newest,
            newest_recoverable_commit={
                "revision_id": latest_revision["id"],
                "report_id": latest_revision["report_id"],
                "number": latest_revision["number"],
                "database_created_at_utc": latest_revision["created_at"],
                "timestamp_precision": "SQLite timestamp: one second; request start/end bracket in ledger",
                "marker": latest_marker,
                "request": latest_request,
            },
            newest_recovered_ack_age_seconds=time.time() - newest["end_epoch"] if newest else None,
            referenced_paths=paths,
            themes=len([p for p in (root / "themes").rglob("*") if p.is_file()]),
            documents=document_count,
            checks=[
                "SQLite integrity/FK",
                "revision digests and current report pointers",
                "every revision has its transactional audit",
                "every pre-boundary HTTP acknowledgement has its HTTP audit",
                "all post-boundary requests excluded",
                "complete recovered audit prefix matches live",
                "referenced paths present",
                "fixture document count",
                "restored sessions revoked and files 0600",
            ],
        )


def open_restored(root):
    import http.cookiejar
    import urllib.error
    import urllib.request

    origin = "http://127.0.0.1:8001"
    env = os.environ | {"OFC_DATA_DIR": root, "OFC_CORS_ORIGINS": origin}
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8001",
            "--no-access-log",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )
        for _ in range(120):
            try:
                opener.open(origin + "/api/health", timeout=1).close()
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise RuntimeError("Restored service did not start")
        request = urllib.request.Request(
            origin + "/api/auth/login",
            json.dumps({"username": "editor0", "password": "synthetic-editor-password"}).encode(),
            {"Content-Type": "application/json", "Origin": origin},
        )
        opener.open(request, timeout=30).close()
        with opener.open(origin + "/api/reports/1", timeout=30) as response:
            report = json.loads(response.read())
        with sqlite3.connect(Path(root) / "db/ofc.sqlite3") as db:
            expected = db.execute(
                "SELECT body_md FROM report_revisions WHERE id=?", (report["current_revision_id"],)
            ).fetchone()[0]
        assert report["body_md"] == expected and "BOUNDARY:" in expected
        return {
            "actor": "editor0",
            "endpoint": "GET /api/reports/1",
            "status": 200,
            "version": report["version"],
            "revision_id": report["current_revision_id"],
            "body_sha256": hashlib.sha256(expected.encode()).hexdigest(),
            "verified_epoch": time.time(),
            "host_scope": "replacement process on Spock",
        }
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "seed":
        seed()
    elif command == "backup":
        traced_backup(*sys.argv[2:])
    elif command == "verify":
        print(
            json.dumps(
                verify(sys.argv[2], sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else None)
            )
        )
    elif command == "open":
        print(json.dumps(open_restored(sys.argv[2])))
