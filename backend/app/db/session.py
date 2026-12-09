"""Sessions: serving checks schema, only the offline migration command changes it."""

from collections.abc import Generator

from fastapi import Request
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import get_settings

_engine = None
_SessionLocal = None
SCHEMA_VERSION = "0001_hardening"


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_engine(
            f"sqlite:///{get_settings().db_path}",
            connect_args={"check_same_thread": False, "timeout": 15},
            poolclass=NullPool,
        )

        @event.listens_for(_engine, "connect")
        def configure(dbapi, _):
            dbapi.execute("PRAGMA foreign_keys=ON")
            dbapi.execute("PRAGMA busy_timeout=15000")

        _SessionLocal = sessionmaker(bind=_engine, autoflush=False)
    return _engine


def init_db():
    with get_engine().connect() as conn:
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
