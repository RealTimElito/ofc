import concurrent.futures
import sqlite3
import threading

import pytest
from app.audit_writer import AuditWriter
from app.config import get_settings
from app.db.session import get_engine
from sqlalchemy.orm import Session


def values(ident):
    return {
        "action": "batch-test",
        "object_ref": str(ident),
        "decision": "allow",
        "correlation_id": f"batch-{ident}",
    }


def test_concurrent_acknowledgements_are_already_persisted(app_env):
    writer = AuditWriter(get_engine())
    barrier = threading.Barrier(8)

    def submit(ident):
        barrier.wait(timeout=5)
        writer.write(values(ident))
        # A new reader must see this record immediately after acknowledgement.
        with sqlite3.connect(get_settings().db_path) as db:
            assert (
                db.execute(
                    "SELECT count(*) FROM audit_events WHERE correlation_id=?", (f"batch-{ident}",)
                ).fetchone()[0]
                == 1
            )

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(submit, range(8)))
    finally:
        writer.close()
    assert not writer.thread.is_alive()


def test_commit_failure_is_not_acknowledged_and_worker_recovers(app_env, monkeypatch):
    writer = AuditWriter(get_engine())

    def fail(_):
        raise OSError("synthetic storage failure")

    try:
        with monkeypatch.context() as context:
            context.setattr(Session, "commit", fail)
            with pytest.raises(OSError, match="storage failure"):
                writer.write(values("failed"))
        writer.write(values("recovered"))
        with sqlite3.connect(get_settings().db_path) as db:
            assert db.execute(
                "SELECT correlation_id FROM audit_events WHERE action='batch-test'"
            ).fetchall() == [("batch-recovered",)]
    finally:
        writer.close()
