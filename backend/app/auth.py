"""Offline local accounts; bootstrap and recovery are operator commands only."""

import secrets
import time
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_engine
from app.models import (
    AuditEvent,
    BrowserSession,
    LoginThrottle,
    Membership,
    Project,
    SourceShare,
    User,
)
from app.security import digest, principal_for

router = APIRouter()
hasher = PasswordHasher()
_DUMMY = hasher.hash(secrets.token_urlsafe(32))


class Login(BaseModel):
    username: str = Field(max_length=120)
    password: str = Field(max_length=1024)


class Account(Login):
    admin: bool = False


class ProjectInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class MemberInput(BaseModel):
    user_id: int
    role: Literal["author", "reviewer"]


class ShareInput(BaseModel):
    kind: Literal["documents", "uploaded_files", "saved_queries", "db_connections"]
    object_id: int
    project_id: int


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response):
    # JSON + origin enforcement also protects login against login-CSRF.
    origin = request.headers.get("origin")
    if origin and origin not in get_settings().cors_origins:
        raise HTTPException(403, "Origin denied")
    key = digest(body.username.casefold())
    now = time.time()
    with Session(get_engine()) as db:
        throttle = db.get(LoginThrottle, key)
        if throttle and throttle.until > now and throttle.failures >= 5:
            raise HTTPException(429, "Too many login attempts; try again later")
        user = db.scalar(select(User).where(User.username == body.username))
        try:
            valid = hasher.verify(user.password_hash if user else _DUMMY, body.password)
        except VerificationError:
            valid = False
        if not valid or not user or user.disabled:
            if not throttle:
                throttle = LoginThrottle(key=key, failures=0, until=0)
                db.add(throttle)
            if throttle.until < now:
                throttle.failures = 0
            throttle.failures += 1
            throttle.until = now + 900
            db.commit()
            raise HTTPException(401, "Invalid credentials")
        if throttle:
            db.delete(throttle)
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        project = (
            db.scalar(select(Project.id).order_by(Project.id))
            if user.admin
            else db.scalar(
                select(Membership.project_id)
                .where(Membership.user_id == user.id)
                .order_by(Membership.project_id)
            )
        )
        s = get_settings()
        db.add(
            BrowserSession(
                token_hash=digest(token),
                user_id=user.id,
                project_id=project,
                csrf_hash=digest(csrf),
                expires=now + s.ofc_session_seconds,
            )
        )
        db.commit()
        response.set_cookie(
            "ofc_session",
            token,
            httponly=True,
            secure=s.ofc_cookie_secure,
            samesite="strict",
            max_age=s.ofc_session_seconds,
        )
        response.set_cookie(
            "ofc_csrf",
            csrf,
            httponly=False,
            secure=s.ofc_cookie_secure,
            samesite="strict",
            max_age=s.ofc_session_seconds,
        )
        request.state.login_principal = principal_for(db, user.id, project)
        return {"id": user.id, "username": user.username, "admin": user.admin}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    with Session(get_engine()) as db:
        db.execute(
            delete(BrowserSession).where(
                BrowserSession.token_hash == digest(request.cookies.get("ofc_session", ""))
            )
        )
        db.commit()
    response.delete_cookie("ofc_session")
    response.delete_cookie("ofc_csrf")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request):
    p = request.state.principal
    with Session(get_engine()) as db:
        user = db.get(User, p.user_id)
        return {
            "id": user.id,
            "username": user.username,
            "admin": user.admin,
            "project_id": p.project_id,
            "role": p.role,
        }


@router.get("/auth/projects")
def projects(request: Request):
    p = request.state.principal
    with Session(get_engine()) as db:
        q = select(Project)
        if not p.admin:
            q = q.where(
                Project.holding.is_(False),
                Project.id.in_(
                    select(Membership.project_id).where(Membership.user_id == p.user_id)
                ),
            )
        return [{"id": r.id, "name": r.name, "holding": r.holding} for r in db.scalars(q)]


@router.post("/auth/project/{project_id}")
def choose_project(project_id: int, request: Request):
    with Session(get_engine()) as db:
        principal_for(db, request.state.principal.user_id, project_id)
        session = db.get(BrowserSession, digest(request.cookies.get("ofc_session", "")))
        session.project_id = project_id
        db.commit()
    return {"ok": True}


@router.post("/admin/users")
def create_user(body: Account):
    if len(body.password) < 14:
        raise HTTPException(400, "Password must be at least 14 characters")
    with Session(get_engine()) as db:
        if db.scalar(select(User.id).where(User.username == body.username)):
            raise HTTPException(409, "Username already exists")
        user = User(
            username=body.username, password_hash=hasher.hash(body.password), admin=body.admin
        )
        db.add(user)
        db.commit()
        return {"id": user.id, "username": user.username, "admin": user.admin}


@router.get("/admin/users")
def users():
    with Session(get_engine()) as db:
        return [
            {"id": u.id, "username": u.username, "admin": u.admin, "disabled": u.disabled}
            for u in db.scalars(select(User))
        ]


@router.post("/admin/users/{user_id}/revoke")
def revoke(user_id: int, request: Request):
    if user_id == request.state.principal.user_id:
        raise HTTPException(400, "Use another administrator to revoke this account")
    with Session(get_engine()) as db:
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(404, "User not found")
        user.disabled = True
        db.execute(delete(BrowserSession).where(BrowserSession.user_id == user_id))
        db.commit()
    return {"ok": True}


@router.post("/admin/projects")
def create_project(body: ProjectInput):
    with Session(get_engine()) as db:
        row = Project(name=body.name)
        db.add(row)
        db.commit()
        return {"id": row.id, "name": row.name}


@router.put("/admin/projects/{project_id}/members")
def membership(project_id: int, body: MemberInput):
    with Session(get_engine()) as db:
        project = db.get(Project, project_id)
        if not project or not db.get(User, body.user_id):
            raise HTTPException(404, "Project or user missing")
        if project.holding:
            raise HTTPException(403, "Legacy holding project is administrator-only")
        member = db.scalar(
            select(Membership).where(
                Membership.user_id == body.user_id, Membership.project_id == project_id
            )
        )
        if member:
            member.role = body.role
        else:
            db.add(Membership(user_id=body.user_id, project_id=project_id, role=body.role))
        db.commit()
    return {"ok": True}


@router.delete("/admin/projects/{project_id}/members/{user_id}")
def remove_member(project_id: int, user_id: int):
    with Session(get_engine()) as db:
        db.execute(
            delete(Membership).where(
                Membership.user_id == user_id, Membership.project_id == project_id
            )
        )
        db.commit()
    return {"ok": True}


@router.post("/admin/shares")
def share(body: ShareInput, request: Request):
    from app.models import Scoped

    with Session(get_engine()) as db:
        model = next(m for m in Scoped.__subclasses__() if m.__tablename__ == body.kind)
        row = db.get(model, body.object_id)
        target = db.get(Project, body.project_id)
        if (
            not row
            or row.workspace_id != request.state.principal.project_id
            or not target
            or target.holding
        ):
            raise HTTPException(404, "Source or target not available")
        if db.get(Project, row.workspace_id).holding:
            raise HTTPException(403, "Assign legacy data before sharing")
        existing = db.scalar(
            select(SourceShare).where(
                SourceShare.kind == body.kind,
                SourceShare.object_id == body.object_id,
                SourceShare.project_id == body.project_id,
            )
        )
        if not existing:
            existing = SourceShare(**body.model_dump())
            db.add(existing)
            db.commit()
        return {"id": existing.id}


@router.delete("/admin/shares/{share_id}")
def unshare(share_id: int):
    with Session(get_engine()) as db:
        row = db.get(SourceShare, share_id)
        if not row:
            raise HTTPException(404, "Share missing")
        from sqlalchemy import update

        from app.models import ReportProject

        db.execute(
            update(ReportProject)
            .where(ReportProject.workspace_id == row.project_id)
            .values(style_notes_md="", style_notes_key="")
        )
        from app.services.style_cache import clear_style_cache

        clear_style_cache(get_settings().style_cache_dir / f"project_{row.project_id}")
        db.delete(row)
        db.commit()
    return {"ok": True}


@router.get("/admin/audit")
def audit_log(limit: int = 100):
    with Session(get_engine()) as db:
        return list(
            db.scalars(
                select(AuditEvent).order_by(AuditEvent.id.desc()).limit(max(1, min(limit, 500)))
            )
        )
