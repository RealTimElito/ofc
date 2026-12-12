"""Bounded read-only source queries. No driver/options chosen by untrusted DSNs."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import sqlglot
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from sqlglot import exp

from app.config import get_settings
from app.models import DbConnection, SavedQuery
from app.services.crypto import decrypt_secret

_SLOTS = threading.BoundedSemaphore(2)
_ALLOWED_FUNCTIONS = {
    "COUNT",
    "SUM",
    "AVG",
    "MIN",
    "MAX",
    "ROUND",
    "ABS",
    "COALESCE",
    "NULLIF",
    "CAST",
    "LOWER",
    "UPPER",
    "LENGTH",
    "SUBSTRING",
    "CONCAT",
    "EXTRACT",
    "DATE",
    "STRFTIME",
}


def assert_readonly_sql(sql: str) -> None:
    if len(sql) > 20000:
        raise ValueError("Query too long")
    try:
        trees = sqlglot.parse(sql)
    except sqlglot.errors.ParseError as exc:
        raise ValueError("Invalid SELECT query") from exc
    if len(trees) != 1 or not isinstance(trees[0], exp.Query):
        raise ValueError("Exactly one SELECT query is required")
    for node in trees[0].walk():
        if isinstance(node, (exp.DDL, exp.DML, exp.Command, exp.Into, exp.Lock)):
            raise ValueError("Only read-only SELECT queries are allowed")
        if isinstance(node, exp.Func):
            name = node.name.upper() if isinstance(node, exp.Anonymous) else node.sql_name()
            if name not in _ALLOWED_FUNCTIONS:
                raise ValueError("Query uses an unapproved function")


def validate_connection(dialect: str, dsn: str):
    settings = get_settings()
    if dialect == "sqlite":
        if dsn.startswith("sqlite:"):
            url = make_url(dsn)
            if url.drivername != "sqlite" or url.query:
                raise ValueError("SQLite options are not permitted")
            dsn = url.database or ""
        path = Path(dsn).resolve(strict=True)
        roots = [
            Path(v.strip()).resolve() for v in settings.ofc_sqlite_roots.split(",") if v.strip()
        ]
        if (
            not path.is_file()
            or not any(path.is_relative_to(r) for r in roots)
            or path.is_relative_to(settings.ofc_data_dir.resolve())
        ):
            raise ValueError("SQLite source must be in an approved root outside application data")
        for secret in (settings.ofc_secret_key_file, settings.ofc_keyring_file):
            if secret and path == Path(secret).resolve():
                raise ValueError("Secret files cannot be sources")
        return path
    drivers = {"postgresql": {"postgresql", "postgresql+psycopg2"}, "mysql": {"mysql+pymysql"}}
    url = make_url(dsn)
    if dialect not in drivers or url.drivername not in drivers[dialect] or url.query:
        raise ValueError("Unapproved database driver or DSN options")
    port = url.port or (5432 if dialect == "postgresql" else 3306)
    host = f"{url.host}:{port}"
    if not url.host or host not in {v.strip() for v in settings.ofc_allowed_db_hosts.split(",")}:
        raise ValueError("Database destination is not approved")
    if not url.username or not url.database:
        raise ValueError("Read-only identity and database required")
    return url.set(drivername="postgresql+psycopg2" if dialect == "postgresql" else "mysql+pymysql")


def build_engine(connection: DbConnection):
    target = validate_connection(connection.dialect, decrypt_secret(connection.dsn_enc))
    settings = get_settings()
    if connection.dialect == "sqlite":

        def connect():
            db = sqlite3.connect(
                "file:" + quote(str(target)) + "?mode=ro",
                uri=True,
                timeout=settings.ofc_query_timeout_seconds,
            )
            db.execute("PRAGMA query_only=ON")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, settings.ofc_query_max_bytes)
            db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 20000)
            deadline = time.monotonic() + settings.ofc_query_timeout_seconds
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            denied = {
                sqlite3.SQLITE_ATTACH,
                sqlite3.SQLITE_DETACH,
                sqlite3.SQLITE_INSERT,
                sqlite3.SQLITE_UPDATE,
                sqlite3.SQLITE_DELETE,
                sqlite3.SQLITE_PRAGMA,
            }
            db.set_authorizer(
                lambda action, arg1, arg2, *rest: (
                    sqlite3.SQLITE_OK
                    if action == sqlite3.SQLITE_PRAGMA
                    and arg1 == "read_uncommitted"
                    and arg2 is None
                    else (sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
                )
            )
            return db

        return create_engine("sqlite://", creator=connect, poolclass=NullPool)
    options = {"connect_timeout": settings.ofc_query_timeout_seconds}
    if connection.dialect == "mysql":
        options.update(
            read_timeout=settings.ofc_query_timeout_seconds,
            write_timeout=settings.ofc_query_timeout_seconds,
            local_infile=False,
        )
    return create_engine(target, connect_args=options, poolclass=NullPool, hide_parameters=True)


def run_query(connection: DbConnection, sql: str, limit: int = 500) -> dict[str, Any]:
    assert_readonly_sql(sql)
    if not _SLOTS.acquire(blocking=False):
        raise ValueError("Query capacity exceeded; retry later")
    engine = None
    try:
        engine = build_engine(connection)
        settings = get_settings()
        limit = max(1, min(limit, 500))
        size = 0
        rows = []
        truncated = False
        with engine.connect() as conn:
            if connection.dialect == "postgresql":
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                conn.exec_driver_sql(
                    f"SET LOCAL statement_timeout = {settings.ofc_query_timeout_seconds * 1000}"
                )
                conn.exec_driver_sql("SET LOCAL lock_timeout = 1000")
                conn = conn.execution_options(stream_results=True, max_row_buffer=limit + 1)
            elif connection.dialect == "mysql":
                conn.exec_driver_sql(
                    f"SET SESSION MAX_EXECUTION_TIME={settings.ofc_query_timeout_seconds * 1000}"
                )
                conn.exec_driver_sql("START TRANSACTION READ ONLY")
                conn = conn.execution_options(stream_results=True, max_row_buffer=limit + 1)
            bounded = f"SELECT * FROM ({sql.strip().rstrip(';')}) AS ofc_bounded LIMIT {limit + 1}"
            with conn.execute(text(bounded)) as result:
                columns = list(result.keys())
                for i, row in enumerate(result):
                    if i >= limit:
                        truncated = True
                        break
                    item = {col: _jsonable(row._mapping[col]) for col in columns}
                    size += len(json.dumps(item, ensure_ascii=False).encode())
                    if size > settings.ofc_query_max_bytes:
                        raise ValueError("Query result byte budget exceeded")
                    rows.append(item)
        return {"columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated}
    except Exception:
        # Driver messages often include SQL/DSNs/result values; callers get a stable code.
        raise ValueError("Source query failed, timed out, or exceeded policy limits") from None
    finally:
        if engine is not None:
            engine.dispose()
        _SLOTS.release()


def query_as_markdown(connection: DbConnection, saved: SavedQuery, limit: int = 200) -> str:
    data = run_query(connection, saved.sql_text, limit=limit)
    lines = [f"### Query: {saved.name}", f"_purpose: {saved.purpose}_", ""]
    if not data["rows"]:
        lines.append("_(no rows)_")
        return "\n".join(lines)

    if saved.purpose in ("examples", "both") and saved.example_body_column:
        col = saved.example_body_column
        for i, row in enumerate(data["rows"], start=1):
            body = row.get(col, "")
            meta = {k: v for k, v in row.items() if k != col}
            lines.append(f"#### Example report {i}")
            if meta:
                lines.append(f"Metadata: `{json.dumps(meta, default=str)}`")
            lines.append("")
            lines.append(str(body))
            lines.append("")
        return "\n".join(lines)

    # Tabular results
    cols = data["columns"]
    lines.append("| " + " | ".join(cols) + " |")
    lines.append("| " + " | ".join("---" for _ in cols) + " |")
    for row in data["rows"]:
        cells = [str(row.get(c, "")).replace("|", "\\|").replace("\n", " ") for c in cols]
        lines.append("| " + " | ".join(cells) + " |")
    if data["truncated"]:
        lines.append("")
        lines.append(f"_Truncated to {limit} rows._")
    return "\n".join(lines)


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
