"""Disposable launcher: trace unchanged API without patching its image/source.

No SQL values, credentials or response bodies are recorded. Timings overlap:
SQL and commit are subsets of auth/route/audit, not additional durations.
"""

import asyncio
import contextvars
import sys
import time

sys.path.insert(0, "/app")

import uvicorn
from app import security
from app.db.session import get_engine
from sqlalchemy import event

spans = contextvars.ContextVar("latency_spans", default=None)
original_thread = asyncio.to_thread

try:
    from app.db.write_gate import WriteGate
except ImportError:
    pass  # The preserved reference has no writer admission gate.
else:
    original_acquire = WriteGate.acquire

    def traced_acquire(self):
        start = time.perf_counter()
        try:
            return original_acquire(self)
        finally:
            record = spans.get()
            if record is not None:
                record["write_admission"] = (
                    record.get("write_admission", 0) + (time.perf_counter() - start) * 1000
                )

    WriteGate.acquire = traced_acquire


async def traced_thread(func, *args, **kwargs):
    start = time.perf_counter()
    try:
        return await original_thread(func, *args, **kwargs)
    finally:
        record = spans.get()
        if record is not None and func.__name__ in ("authenticate", "audit"):
            record[func.__name__] = (time.perf_counter() - start) * 1000


asyncio.to_thread = traced_thread
engine = get_engine()
original_commit = engine.dialect.do_commit


def commit(connection):
    start = time.perf_counter()
    try:
        return original_commit(connection)
    finally:
        record = spans.get()
        if record is not None:
            record["commit"] = record.get("commit", 0) + (time.perf_counter() - start) * 1000


engine.dialect.do_commit = commit


@event.listens_for(engine, "before_cursor_execute")
def before_sql(conn, cursor, statement, params, context, many):
    context.trace_start = time.perf_counter()


@event.listens_for(engine, "after_cursor_execute")
def after_sql(conn, cursor, statement, params, context, many):
    record = spans.get()
    if record is not None:
        # A verb only, never SQL text/parameters.
        verb = statement.split()[0].lower()
        name = verb if verb in ("select", "insert", "update", "begin") else "other_sql"
        record[name] = record.get(name, 0) + (time.perf_counter() - context.trace_start) * 1000


original_auth = security.authenticate_request


async def traced_auth(request, call_next):
    token = spans.set({})

    async def route(req):
        start = time.perf_counter()
        try:
            return await call_next(req)
        finally:
            spans.get()["route"] = (time.perf_counter() - start) * 1000

    try:
        response = await original_auth(request, route)
        response.headers["Server-Timing"] = ", ".join(
            f"{name};dur={value:.3f}" for name, value in spans.get().items()
        )
        return response
    finally:
        spans.reset(token)


security.authenticate_request = traced_auth
if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, access_log=False, limit_concurrency=32)
