"""Explicit, offline assignment of quarantined legacy rows. Dry-run by default."""

import json

from sqlalchemy import select, text

from app.models import (
    AuditEvent,
    DbConnection,
    Document,
    LlmProfile,
    Membership,
    PipelineRun,
    Project,
    ReportProject,
    SavedQuery,
    UploadedFile,
    User,
)

MODELS = {
    "connections": DbConnection,
    "queries": SavedQuery,
    "files": UploadedFile,
    "documents": Document,
    "profiles": LlmProfile,
    "reports": ReportProject,
}


def assign(db, manifest, *, apply=False):
    if set(manifest) - {"project_id", "owner_id", "rows"}:
        raise ValueError("Unknown manifest keys")
    db.execute(text("BEGIN IMMEDIATE"))
    target = db.get(Project, manifest["project_id"])
    owner = db.get(User, manifest["owner_id"])
    if not target or target.holding or not owner or owner.disabled:
        raise ValueError("An active owner and non-holding target project are required")
    member = db.scalar(
        select(Membership).where(Membership.project_id == target.id, Membership.user_id == owner.id)
    )
    if not owner.admin and (not member or member.role != "author"):
        raise ValueError("Owner must be an author in the target project")
    if set(manifest["rows"]) - set(MODELS):
        raise ValueError("Unknown object collection")
    rows = {}
    for kind, ids in manifest["rows"].items():
        if (
            not isinstance(ids, list)
            or not ids
            or any(type(i) is not int for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Each collection must contain unique explicit integer IDs")
        for ident in ids:
            row = db.get(MODELS[kind], ident)
            if not row or row.workspace_id != 1:
                raise ValueError("Assignment accepts only existing holding-project rows")
            rows[(kind, ident)] = row

    def reference(kind, ident):
        if ident is None:
            return
        row = rows.get((kind, ident)) or db.get(MODELS[kind], ident)
        if not row or (kind, ident) not in rows and row.workspace_id != target.id:
            raise ValueError("Manifest must include every referenced source, connector and report")

    for (kind, ident), row in rows.items():
        if kind == "queries":
            reference("connections", row.connection_id)
        if kind == "documents":
            reference("reports", row.source_report_id)
        if kind == "reports":
            if row.current_revision_id:
                raise ValueError("Reviewed revisions cannot be reassigned by the legacy tool")
            reference("profiles", row.llm_profile_id)
            for field, collection in [
                ("file_ids_json", "files"),
                ("example_file_ids_json", "files"),
                ("query_ids_json", "queries"),
                ("document_ids_json", "documents"),
            ]:
                for value in json.loads(getattr(row, field)):
                    reference(collection, value)
    result = {
        "project_id": target.id,
        "owner_id": owner.id,
        "rows": manifest["rows"],
        "applied": apply,
    }
    if apply:
        for (kind, ident), row in rows.items():
            row.workspace_id = target.id
            if kind == "reports":
                row.owner_id = owner.id
                # Context derived while quarantined must not be reused after assignment.
                row.style_notes_md = row.style_notes_key = ""
                for run in db.scalars(select(PipelineRun).where(PipelineRun.project_id == ident)):
                    run.workspace_id = target.id
            db.add(
                AuditEvent(
                    actor=None,
                    project_id=target.id,
                    action="legacy_assign",
                    object_ref=f"{kind}:{ident}",
                    decision="allow",
                    correlation_id="offline-operator",
                )
            )
        db.commit()
    else:
        db.rollback()
    return result


def map_docx(db, document_id, upload_id):
    """Resolve one ambiguous binary by explicit object IDs, preserving the original."""
    import shutil
    import uuid
    from pathlib import Path

    from app.config import get_settings
    from app.models import MigrationIssue
    from app.services.ingestion import contained, validate_upload

    db.execute(text("BEGIN IMMEDIATE"))
    document, upload = db.get(Document, document_id), db.get(UploadedFile, upload_id)
    if not document or not upload or document.workspace_id != upload.workspace_id:
        raise ValueError("Both objects must exist in the same project")
    if document.source_revision_id:
        raise ValueError("Published documents are immutable")
    settings = get_settings()
    source = contained(Path(upload.stored_path), settings.uploads_dir)
    if source.suffix.lower() != ".docx":
        raise ValueError("The explicit source must be DOCX")
    validate_upload(source)
    target = settings.library_docx_dir / (str(uuid.uuid4()) + ".docx")
    try:
        shutil.copyfile(source, target)
        document.stored_docx_path = str(target)
        for issue in db.scalars(
            select(MigrationIssue).where(MigrationIssue.object_ref == f"document:{document.id}")
        ):
            issue.resolved = True
        db.add(
            AuditEvent(
                actor=None,
                project_id=document.workspace_id,
                action="legacy_binary_mapping",
                object_ref=f"document:{document.id}/upload:{upload.id}",
                decision="allow",
                correlation_id="offline-operator",
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        target.unlink(missing_ok=True)
        raise
    return {"document_id": document_id, "upload_id": upload_id, "mapped": True}
