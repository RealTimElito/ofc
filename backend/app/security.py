"""Project boundaries apply in services and workers as well as HTTP handlers."""

import asyncio
import hashlib
import re
import secrets
import time
import uuid
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session, with_loader_criteria

from app.db.session import get_engine
from app.models import (
    Approval,
    BrowserSession,
    Membership,
    Project,
    ReportProject,
    ReportRevision,
    Scoped,
    SourceShare,
    User,
)

SHAREABLE = {"documents", "uploaded_files", "saved_queries", "db_connections"}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Principal:
    user_id: int
    project_id: int | None
    role: str
    admin: bool = False


def principal_for(db, user_id, project_id):
    user = db.get(User, user_id)
    if not user or user.disabled:
        raise HTTPException(401, "Session revoked")
    if project_id is None:
        return Principal(user.id, None, "none", user.admin)
    project = db.get(Project, project_id)
    member = db.scalar(
        select(Membership).where(Membership.user_id == user_id, Membership.project_id == project_id)
    )
    if not project or (project.holding and not user.admin) or (not user.admin and not member):
        raise HTTPException(403, "Project access revoked")
    return Principal(user.id, project_id, "admin" if user.admin else member.role, user.admin)


class ScopedSession(Session):
    def __init__(self, *args, principal, **kwargs):
        super().__init__(*args, **kwargs)
        self.info["principal"] = principal

    def get(self, entity, ident, **kwargs):
        if issubclass(entity, Scoped):
            # SELECT every time: identity-map hits must not bypass revocation or grants.
            return self.scalar(
                select(entity).where(entity.id == ident).execution_options(populate_existing=True)
            )
        return super().get(entity, ident, **kwargs)


def recheck(db):
    p = db.info["principal"]
    with Session(get_engine()) as auth:
        return principal_for(auth, p.user_id, p.project_id)


@event.listens_for(ScopedSession, "do_orm_execute")
def scope_reads(state):
    p = recheck(state.session)
    if state.is_select:
        for mapper in list(Scoped.__subclasses__()):
            allowed = mapper.workspace_id == p.project_id
            if mapper.__tablename__ in SHAREABLE:
                grants = select(SourceShare.object_id).where(
                    SourceShare.kind == mapper.__tablename__, SourceShare.project_id == p.project_id
                )
                allowed = or_(allowed, mapper.id.in_(grants))
            state.statement = state.statement.options(
                with_loader_criteria(mapper, allowed, include_aliases=True)
            )
    elif state.is_update or state.is_delete:
        mapper = state.bind_mapper
        if mapper and issubclass(mapper.class_, Scoped):
            if p.role not in ("admin", "author"):
                raise HTTPException(403, "Write permission required")
            state.statement = state.statement.where(mapper.class_.workspace_id == p.project_id)


@event.listens_for(ScopedSession, "before_flush")
def scope_writes(db, *_):
    from app.models import Document

    p = recheck(db)
    for row in db.new | db.dirty | db.deleted:
        if isinstance(row, (ReportRevision, Approval)) and row not in db.new:
            raise HTTPException(409, "Review records are immutable")
        if isinstance(row, Document) and row.source_revision_id and row not in db.new:
            raise HTTPException(409, "Published archive records are immutable")
        if not isinstance(row, Scoped):
            continue
        if row in db.new:
            if getattr(row, "workspace_id", None) is None:
                row.workspace_id = p.project_id
            if isinstance(row, ReportProject) and row.owner_id is None:
                row.owner_id = p.user_id
        if row.workspace_id != p.project_id:
            raise HTTPException(403, "Shared sources are read-only")
        if (
            p.role not in ("admin", "author")
            and not db.info.get("editorial_transition")
            and not (row.__class__.__name__ == "PipelineRun" and row.stage == "check")
        ):
            raise HTTPException(403, "Write permission required")
        if isinstance(row, ReportProject):
            validate_selections(db, row)
        if (
            isinstance(row, ReportProject)
            and row not in db.new
            and row.owner_id != p.user_id
            and p.role != "admin"
            and not db.info.get("editorial_transition")
        ):
            raise HTTPException(403, "Only the owner can edit this report")


def audit(p, action, ref, decision, correlation, writer):
    writer.write(
        {
            "actor": p.user_id if p else None,
            "project_id": p.project_id if p else None,
            "action": action[:128],
            "object_ref": ref[:128],
            "decision": decision,
            "correlation_id": correlation,
        }
    )


def require_action(request, p):
    path, method = request.url.path, request.method
    if path.startswith("/api/admin") and not p.admin:
        raise HTTPException(403, "Administrator required")
    if path.startswith(("/api/auth/", "/api/admin")):
        return
    if p.project_id is None:
        raise HTTPException(409, "Select a project first")
    if method in ("GET", "HEAD"):
        return
    # Bounded read-only search uses POST so claim text never enters URLs/logs.
    if method == "POST" and re.fullmatch(
        r"/api/reports/[0-9]+/revisions/[0-9]+/evidence/search", path
    ):
        return
    if path.endswith("/approve"):
        if p.role not in ("admin", "reviewer"):
            raise HTTPException(403, "Reviewer required")
        return
    if method not in ("GET", "HEAD") and path.startswith("/api/reports/"):
        report_id = path.split("/")[3]
        if report_id.isdecimal() and not path.endswith(("/check", "approve")):
            with Session(get_engine()) as db:
                report = db.get(ReportProject, int(report_id))
                if (
                    report
                    and report.workspace_id == p.project_id
                    and report.owner_id != p.user_id
                    and p.role != "admin"
                ):
                    raise HTTPException(403, "Only the owner can edit this report")
    if path.endswith("/check"):
        return
    if (
        path.startswith(("/api/llm", "/api/db/connections", "/api/db/queries"))
        and p.role != "admin"
    ):
        if path.endswith("/preview") or path.endswith("/ping") or path.endswith("/ping-default"):
            return
        raise HTTPException(403, "Connector administrator required")
    if p.role not in ("admin", "author"):
        raise HTTPException(403, "Author permission required")


async def authenticate_request(request, call_next):
    from fastapi.responses import JSONResponse

    cid = str(uuid.uuid4())
    request.state.correlation_id = cid
    p = None
    started = time.monotonic()
    path = request.url.path
    public = path in ("/api/health", "/api/ready", "/api/auth/login") or not path.startswith(
        "/api/"
    )

    def authenticate():
        if public:
            return None
        token = request.cookies.get("ofc_session", "")
        with Session(get_engine()) as db:
            session = db.get(BrowserSession, digest(token))
            if not session or session.expires <= time.time():
                raise HTTPException(401, "Login required")
            principal = principal_for(db, session.user_id, session.project_id)
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                csrf = request.headers.get("x-csrf-token", "")
                if not secrets.compare_digest(digest(csrf), session.csrf_hash):
                    raise HTTPException(403, "CSRF token required")
            require_action(request, principal)
            return principal

    try:
        p = await asyncio.to_thread(authenticate)
        if p:
            request.state.principal = p
        response = await call_next(request)
    except HTTPException as exc:
        response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    response.headers["X-Request-ID"] = cid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    if path.startswith("/api/") and path != "/api/health":
        # Route names and numeric IDs only; no request/query/response bodies or DSNs.
        ref = "/".join(part if part.isdecimal() else "_" for part in path.split("/")[3:])
        route = request.scope.get("route")
        action = request.method + " " + (route.path if route else "/api/denied")
        await asyncio.to_thread(
            audit,
            p or getattr(request.state, "login_principal", None),
            action,
            ref,
            str(response.status_code),
            cid,
            request.app.state.audit_writer,
        )
    import json
    import logging

    logging.getLogger("ofc.requests").info(
        json.dumps(
            {
                "event": "http_request",
                "timestamp": time.time(),
                "correlation_id": cid,
                "status": response.status_code,
                "method": request.method,
                "duration_ms": round((time.monotonic() - started) * 1000, 2),
            }
        )
    )
    return response


def validate_selections(db, report):
    import json

    from app.models import DbConnection, Document, LlmProfile, SavedQuery, UploadedFile

    for field, model in [
        ("file_ids_json", UploadedFile),
        ("example_file_ids_json", UploadedFile),
        ("document_ids_json", Document),
        ("query_ids_json", SavedQuery),
    ]:
        ids = json.loads(getattr(report, field) or "[]")
        if not isinstance(ids, list) or len(ids) > 100 or any(type(i) is not int for i in ids):
            raise HTTPException(400, "Invalid source selection")
        for ident in ids:
            source = db.get(model, ident)
            if not source:
                raise HTTPException(404, "Selected source unavailable")
            if isinstance(source, SavedQuery) and not db.get(DbConnection, source.connection_id):
                raise HTTPException(404, "Query connector unavailable")
    if report.llm_profile_id and not db.get(LlmProfile, report.llm_profile_id):
        raise HTTPException(404, "Selected model profile unavailable")


def cache_dir(db):
    from app.config import get_settings

    return get_settings().style_cache_dir / f"project_{db.info['principal'].project_id}"
