"""Immutable review records and atomic optimistic editorial transitions."""

import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import select, text

from app.models import Approval, ReportProject, ReportRevision
from app.security import recheck
from app.services.evidence import check_snapshot_access


def record_revision(db, report):
    config = {
        "brief": report.brief,
        "file_ids": report.file_ids_json,
        "query_ids": report.query_ids_json,
        "document_ids": report.document_ids_json,
        "example_file_ids": report.example_file_ids_json,
        "use_all_examples": report.use_all_examples,
        "llm_profile_id": report.llm_profile_id,
    }
    from app.models import LlmProfile

    from .llm import config_from_profile, config_from_settings

    profile = db.get(LlmProfile, report.llm_profile_id) if report.llm_profile_id else None
    llm = config_from_profile(profile) if profile else config_from_settings()
    config["model"] = {k: v for k, v in vars(llm).items() if k != "api_key"}
    from . import pipeline

    config["prompt_digest"] = hashlib.sha256(
        "".join(
            getattr(pipeline, k)
            for k in sorted(vars(pipeline))
            if k.endswith("_PROMPT") and isinstance(getattr(pipeline, k), str)
        ).encode()
    ).hexdigest()
    values = {
        "title": report.title,
        "body_md": report.body_md,
        "theme_json": report.theme_json,
        "snapshot_json": report.snapshot_json,
        "config_json": json.dumps(config, sort_keys=True),
    }
    rev = ReportRevision(
        report_id=report.id,
        number=report.version,
        author_id=db.info["principal"].user_id,
        **values,
        digest=hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest(),
    )
    db.add(rev)
    db.flush()
    report.current_revision_id = rev.id
    from app.models import AuditEvent

    p = db.info["principal"]
    db.add(
        AuditEvent(
            actor=p.user_id,
            project_id=p.project_id,
            action="revision_created",
            object_ref=f"report:{report.id}/revision:{rev.id}",
            decision="allow",
            correlation_id=db.info.get("correlation_id", db.info.get("job_id", "operator")),
        )
    )
    report.editorial_status = "draft"
    return rev


def lock_report(db, report_id, expected=None):
    # Acquire the SQLite writer lock before checking version, across processes.
    db.rollback()
    db.execute(text("BEGIN IMMEDIATE"))
    report = db.get(ReportProject, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    if expected is not None and report.version != expected:
        raise HTTPException(409, "Report changed; reload and reconcile your edits")
    return report


def publication_revision(db, report):
    recheck(db)
    if report.editorial_status not in ("approved", "published") or not report.current_revision_id:
        raise HTTPException(409, "Final export requires approval of this exact revision")
    rev = db.get(ReportRevision, report.current_revision_id)
    approval = db.scalar(select(Approval).where(Approval.revision_id == rev.id)) if rev else None
    if (
        not rev
        or not approval
        or rev.number != report.version
        or rev.body_md != report.body_md
        or rev.theme_json != report.theme_json
    ):
        raise HTTPException(409, "Approval does not match current report")
    check_snapshot_access(db, json.loads(rev.snapshot_json))
    return rev
