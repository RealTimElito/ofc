"""SQLAlchemy models for OFC local store."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    holding: Mapped[bool] = mapped_column(default=False)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(Text)
    admin: Mapped[bool] = mapped_column(default=False)
    disabled: Mapped[bool] = mapped_column(default=False)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "project_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    role: Mapped[str] = mapped_column(String(20))


class BrowserSession(Base):
    __tablename__ = "browser_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id"), nullable=True)
    csrf_hash: Mapped[str] = mapped_column(String(64))
    expires: Mapped[float] = mapped_column(Float)


class LoginThrottle(Base):
    __tablename__ = "login_throttle"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(default=0)
    until: Mapped[float] = mapped_column(Float, default=0)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(128))
    object_ref: Mapped[str] = mapped_column(String(128), default="")
    decision: Mapped[str] = mapped_column(String(32))
    correlation_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SourceShare(Base):
    __tablename__ = "source_shares"
    __table_args__ = (UniqueConstraint("kind", "object_id", "project_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    object_id: Mapped[int] = mapped_column(Integer)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))


class MigrationIssue(Base):
    __tablename__ = "migration_issues"
    id: Mapped[int] = mapped_column(primary_key=True)
    object_ref: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(String(128))
    resolved: Mapped[bool] = mapped_column(default=False)


class Scoped:
    workspace_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)


class LlmProfile(Scoped, Base):
    """Named LLM endpoint + credentials (air-gapped friendly)."""

    __tablename__ = "llm_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(String(512))
    api_key_enc: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(256))
    temperature: Mapped[float] = mapped_column(default=0.3)
    max_tokens: Mapped[int] = mapped_column(Integer, default=4096)
    system_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DbConnection(Scoped, Base):
    """Read-only (by convention) database connection for context / examples."""

    __tablename__ = "db_connections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    dialect: Mapped[str] = mapped_column(String(32))  # sqlite|postgresql|mysql
    # Encrypted DSN or JSON connection params
    dsn_enc: Mapped[str] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    queries: Mapped[list["SavedQuery"]] = relationship(back_populates="connection")


class SavedQuery(Scoped, Base):
    """Named SQL used to pull results or example reports."""

    __tablename__ = "saved_queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    connection_id: Mapped[int] = mapped_column(ForeignKey("db_connections.id"))
    name: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(String(32))  # results|examples|both
    sql_text: Mapped[str] = mapped_column(Text)
    # Optional column that holds report body when purpose includes examples
    example_body_column: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    connection: Mapped["DbConnection"] = relationship(back_populates="queries")


class UploadedFile(Scoped, Base):
    __tablename__ = "uploaded_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    original_name: Mapped[str] = mapped_column(String(512))
    stored_path: Mapped[str] = mapped_column(String(1024))
    mime_type: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    role: Mapped[str] = mapped_column(String(32), default="context")  # context|example|both
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Document(Scoped, Base):
    """Finished / imported documents usable as examples or archive."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(256))
    filename: Mapped[str] = mapped_column(String(512), default="")
    format: Mapped[str] = mapped_column(String(32), default="markdown")  # markdown|docx|text
    body_md: Mapped[str] = mapped_column(Text, default="")
    # Durable copy of original .docx for theme import (independent of uploads/)
    stored_docx_path: Mapped[str] = mapped_column(String(1024), default="")
    source_revision_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("report_revisions.id"), unique=True, nullable=True
    )
    source_report_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("report_projects.id"), nullable=True
    )
    # context | example | both — same roles as uploads
    role: Mapped[str] = mapped_column(String(32), default="example")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def has_theme_docx(self) -> bool:
        path = (self.stored_docx_path or "").strip()
        if not path:
            return False
        from pathlib import Path

        return Path(path).is_file()


class ReportProject(Scoped, Base):
    """A report job: brief + selected sources + drafts."""

    __tablename__ = "report_projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(default=1)
    editorial_status: Mapped[str] = mapped_column(String(20), default="draft")
    current_revision_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("report_revisions.id"), nullable=True
    )
    snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    title: Mapped[str] = mapped_column(String(256))
    brief: Mapped[str] = mapped_column(Text, default="")
    # Context / results selections
    file_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    query_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    # Example selections (ignored when use_all_examples is true)
    document_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    example_file_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    use_all_examples: Mapped[bool] = mapped_column(default=True)
    llm_profile_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("llm_profiles.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="draft")
    style_notes_md: Mapped[str] = mapped_column(Text, default="")
    # Fingerprint of the examples blob used to produce style_notes_md
    style_notes_key: Mapped[str] = mapped_column(String(64), default="")
    outline_md: Mapped[str] = mapped_column(Text, default="")
    body_md: Mapped[str] = mapped_column(Text, default="")
    critique_md: Mapped[str] = mapped_column(Text, default="")
    # JSON: fonts, header/footer text, logo filenames under themes/{id}/
    theme_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    runs: Mapped[list["PipelineRun"]] = relationship(back_populates="project")


class PipelineRun(Scoped, Base):
    __tablename__ = "pipeline_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("report_projects.id"))
    stage: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="running")
    log_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    project: Mapped["ReportProject"] = relationship(back_populates="runs")


class ReportRevision(Scoped, Base):
    __tablename__ = "report_revisions"
    __table_args__ = (UniqueConstraint("report_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("report_projects.id"))
    number: Mapped[int] = mapped_column(Integer)
    author_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    title: Mapped[str] = mapped_column(Text)
    body_md: Mapped[str] = mapped_column(Text)
    theme_json: Mapped[str] = mapped_column(Text)
    snapshot_json: Mapped[str] = mapped_column(Text)
    config_json: Mapped[str] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Approval(Scoped, Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True)
    revision_id: Mapped[int] = mapped_column(ForeignKey("report_revisions.id"), unique=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    resolution: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class GenerationJob(Scoped, Base):
    __tablename__ = "generation_jobs"
    __table_args__ = (
        Index(
            "one_active_job_per_report",
            "report_id",
            unique=True,
            sqlite_where=__import__("sqlalchemy").text("status = 'running'"),
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("report_projects.id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    requested_version: Mapped[int] = mapped_column(Integer)
    requested_stage: Mapped[str] = mapped_column(String(32))
    stage: Mapped[str] = mapped_column(String(32), default="queued")
    attempt: Mapped[int] = mapped_column(default=1)
    owner: Mapped[str] = mapped_column(String(36))
    lease_until: Mapped[float] = mapped_column(Float)
    cancel: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(20), default="running")
    outcome: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
