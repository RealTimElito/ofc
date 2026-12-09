"""OFC API entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import router
from app.config import get_settings
from app.db.session import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    init_db()
    # In-process generate tasks die with the process; clear leftover mid-stage rows.
    from app.services.generate_jobs import sweep_stale_jobs_on_startup

    sweep_stale_jobs_on_startup()
    import asyncio

    from app.audit_writer import AuditWriter
    from app.db.session import get_engine

    writer = AuditWriter(get_engine())
    _app.state.audit_writer = writer
    try:
        yield
    finally:
        await asyncio.to_thread(writer.close)


def create_app() -> FastAPI:
    import logging

    logger = logging.getLogger("ofc")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    settings = get_settings()
    app = FastAPI(
        title="OFC — Offline Report Composer",
        description="Air-gapped LLM report pipeline with file + DB context",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    from app.auth import router as auth_router
    from app.security import authenticate_request

    app.middleware("http")(authenticate_request)
    from app.body_limit import BodyLimit

    app.add_middleware(BodyLimit)
    from fastapi.responses import JSONResponse

    @app.exception_handler(ValueError)
    async def invalid_input(_request, _exc):
        return JSONResponse(
            {"detail": "Input rejected by policy or unavailable; inspect the selected inputs"},
            status_code=400,
        )

    app.include_router(auth_router, prefix="/api")
    from app.editorial import router as editorial_router

    app.include_router(editorial_router, prefix="/api")
    from app.observability import router as ops_router

    app.include_router(ops_router, prefix="/api")
    app.include_router(router, prefix="/api")

    # Optional: serve built SPA when present (Docker / air-gap single port)
    static_dir = Path(__file__).resolve().parent.parent / "static"
    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="spa")

    return app


app = create_app()
