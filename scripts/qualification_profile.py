"""Opt-in disposable profiler, mounted into an otherwise unchanged image.

Only numeric timing and random request IDs are emitted. Never SQL, bodies,
credentials, paths, function arguments or exception messages. Output is tmpfs.
"""

import asyncio
import contextvars
import functools
import json
import sqlite3
import sqlite3.dbapi2
import threading
import time

import anyio.to_thread
from sqlalchemy.orm import Session

state = contextvars.ContextVar("qualification_request", default=None)
lock = threading.Lock()
output = open("/tmp/ofc-profile.jsonl", "a", buffering=1)


def emit(phase, elapsed, **values):
    current = state.get()
    if current is None:
        return
    row = {
        "phase": phase,
        "milliseconds": elapsed * 1000,
        "epoch": time.time(),
        "trace": current["trace"],
        **values,
    }
    with lock:
        output.write(json.dumps(row) + "\n")


class Cursor(sqlite3.Cursor):
    def execute(self, sql, *args, **kwargs):
        start = time.monotonic()
        try:
            return super().execute(sql, *args, **kwargs)
        finally:
            first = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else ""
            emit(
                "sqlite_execute",
                time.monotonic() - start,
                kind=first
                if first in ("SELECT", "INSERT", "UPDATE", "DELETE", "BEGIN")
                else "other",
            )


class Connection(sqlite3.Connection):
    def cursor(self, *args, **kwargs):
        return super().cursor(*args, **(kwargs | {"factory": Cursor}))

    def commit(self):
        start = time.monotonic()
        try:
            return super().commit()
        finally:
            emit("sqlite_commit", time.monotonic() - start)


connect = sqlite3.connect
sqlite3.connect = sqlite3.dbapi2.connect = lambda *a, **k: connect(
    *a, **(k | {"factory": Connection})
)
commit = Session.commit


def session_commit(self):
    current = state.get()
    token = None
    if current is None:
        # Audit group commit runs in its own thread; record its member request IDs.
        from app.models import AuditEvent

        ids = sorted({x.correlation_id for x in self.new if isinstance(x, AuditEvent)})
        if ids:
            token = state.set({"trace": "audit:" + ids[0]})
            emit("audit_batch", 0, correlations=ids)
    start = time.monotonic()
    try:
        return commit(self)
    finally:
        emit("session_commit", time.monotonic() - start)
        if token:
            state.reset(token)


Session.commit = session_commit
from app.db.write_gate import WriteGate

acquire = WriteGate.acquire


def gate_acquire(self):
    start = time.monotonic()
    try:
        return acquire(self)
    finally:
        emit("writer_queue", time.monotonic() - start)


WriteGate.acquire = gate_acquire
from app.audit_writer import AuditWriter

write = AuditWriter.write


def audit_write(self, values):
    start = time.monotonic()
    try:
        return write(self, values)
    finally:
        emit("audit_wait_total", time.monotonic() - start)


AuditWriter.write = audit_write
async_thread = asyncio.to_thread
anyio_thread = anyio.to_thread.run_sync


def queued(function, queued_at, phase):
    @functools.wraps(function)
    def call(*args, **kwargs):
        emit(phase, time.monotonic() - queued_at)
        return function(*args, **kwargs)

    return call


async def async_run(function, *args, **kwargs):
    return await async_thread(
        queued(function, time.monotonic(), "async_thread_queue"), *args, **kwargs
    )


async def anyio_run(function, *args, **kwargs):
    return await anyio_thread(
        queued(function, time.monotonic(), "handler_thread_queue"), *args, **kwargs
    )


asyncio.to_thread = async_run
anyio.to_thread.run_sync = anyio_run
from app.main import app as inner


async def app(scope, receive, send):
    if scope["type"] != "http":
        return await inner(scope, receive, send)
    import uuid

    trace = str(uuid.uuid4())
    token = state.set({"trace": trace})
    start = time.monotonic()

    async def sending(message):
        if message["type"] == "http.response.start":
            cid = next(
                (v.decode() for k, v in message.get("headers", []) if k.lower() == b"x-request-id"),
                None,
            )
            emit(
                "response_start",
                time.monotonic() - start,
                correlation_id=cid,
                status=message["status"],
                method=scope["method"],
            )
        await send(message)

    try:
        await inner(scope, receive, sending)
    finally:
        emit("request_total", time.monotonic() - start)
        state.reset(token)
