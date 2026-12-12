import os
import sqlite3
import subprocess
import sys

import pytest
from app.config import get_settings
from app.db.session import get_engine, require_safe_sqlite


def test_wal_read_snapshot_does_not_block_durable_writer(app_env):
    with get_engine().connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert connection.exec_driver_sql("PRAGMA synchronous").scalar() == 2
    path = get_settings().db_path
    with sqlite3.connect(path) as reader:
        reader.execute("BEGIN")
        before = reader.execute("SELECT count(*) FROM audit_events").fetchone()[0]
        code = """import os,sqlite3,sys
db=sqlite3.connect(sys.argv[1],timeout=1)
db.execute('PRAGMA synchronous=FULL')
db.execute("INSERT INTO audit_events(action,object_ref,decision,correlation_id) VALUES('acknowledged','synthetic','allow','kill-test')")
db.commit()
# Simulate process death without closing or checkpointing its connection.
os._exit(0)
"""
        completed = subprocess.run(
            [sys.executable, "-c", code, str(path)], env=os.environ.copy(), timeout=5
        )
        assert completed.returncode == 0
        assert reader.execute("SELECT count(*) FROM audit_events").fetchone()[0] == before
    with sqlite3.connect(path) as reopened:
        assert (
            reopened.execute(
                "SELECT count(*) FROM audit_events WHERE action='acknowledged'"
            ).fetchone()[0]
            == 1
        )
        assert reopened.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_unpatched_sqlite_is_rejected(monkeypatch):
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 51, 2))
    with pytest.raises(RuntimeError, match="WAL-reset"):
        require_safe_sqlite()


def test_invalidated_writer_does_not_strand_admission(app_env):
    engine = get_engine()
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        connection.invalidate()
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO audit_events(action,object_ref,decision,correlation_id) "
            "VALUES('after-invalidation','synthetic','allow','gate')"
        )
    with engine.connect() as connection:
        assert (
            connection.exec_driver_sql(
                "SELECT count(*) FROM audit_events WHERE correlation_id='gate'"
            ).scalar()
            == 1
        )
