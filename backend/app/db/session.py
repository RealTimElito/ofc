"""Sessions: serving checks schema, only the offline migration command changes it."""

import sqlite3
from collections.abc import Generator

from fastapi import Request
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.config import get_settings

_engine = None
_SessionLocal = None
SCHEMA_VERSION = "0001_hardening"


def require_safe_sqlite():
    version = sqlite3.sqlite_version_info
    if not (
        version >= (3, 51, 3)
        or (3, 50, 7) <= version < (3, 51, 0)
        or (3, 44, 6) <= version < (3, 45, 0)
    ):
        raise RuntimeError("SQLite with the WAL-reset fix is required (3.51.3+)")


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_engine(
            f"sqlite:///{get_settings().db_path}",
            connect_args={"check_same_thread": False, "timeout": 15},
            # Retain connections so the last close does not checkpoint/reopen WAL
            # after every request. Bound both connections and waiting time.
            poolclass=QueuePool,
            pool_size=8,
            # Scoped authorization may borrow a second connection while holding
            # its request connection. Leave room for all 32 API requests + jobs.
            max_overflow=72,
            pool_timeout=15,
        )

        @event.listens_for(_engine, "connect")
        def configure(dbapi, _):
            dbapi.execute("PRAGMA foreign_keys=ON")
            dbapi.execute("PRAGMA busy_timeout=15000")
            dbapi.execute("PRAGMA synchronous=FULL")
            dbapi.execute("PRAGMA wal_autocheckpoint=1000")

        from app.db.write_gate import WriteGate

        writers = WriteGate()

        @event.listens_for(_engine, "before_cursor_execute")
        def admit_writer(conn, cursor, statement, params, context, many):
            tokens = statement.lstrip().upper().split(None, 2)
            writes = tokens and (
                tokens[0] in ("INSERT", "UPDATE", "DELETE", "REPLACE")
                or tokens[:2] == ["BEGIN", "IMMEDIATE"]
            )
            if writes and not conn.info.get("ofc_write_admitted"):
                writers.acquire()
                conn.info["ofc_write_admitted"] = True

        @event.listens_for(_engine, "checkin")
        def release_writer(dbapi, record):
            # Pool return occurs AFTER commit/rollback (including failed requests),
            # unlike SQLAlchemy's before-commit event. Never release a live writer.
            if record.info.pop("ofc_write_admitted", False):
                writers.release()

        @event.listens_for(_engine, "invalidate")
        def invalidated_writer(dbapi, record, exception):
            # A broken DBAPI connection is discarded rather than checked in.
            release_writer(dbapi, record)

        _SessionLocal = sessionmaker(bind=_engine, autoflush=False)
    return _engine


def init_db():
    require_safe_sqlite()
    with get_engine().connect() as conn:
        if conn.exec_driver_sql("PRAGMA journal_mode").scalar() != "wal":
            raise RuntimeError("Database requires offline WAL setup: python -m app.manage migrate")
        try:
            version = conn.execute(text("select version_num from alembic_version")).scalar()
        except Exception as exc:
            raise RuntimeError(
                "Database requires offline migration: python -m app.manage migrate"
            ) from exc
        if version != SCHEMA_VERSION:
            raise RuntimeError("Database schema does not match this release")
        if conn.execute(text("PRAGMA foreign_key_check")).first():
            raise RuntimeError("Database integrity check failed")


def get_db(request: Request) -> Generator[Session, None, None]:
    from app.security import ScopedSession

    with ScopedSession(bind=get_engine(), principal=request.state.principal) as db:
        db.info["correlation_id"] = request.state.correlation_id
        yield db
