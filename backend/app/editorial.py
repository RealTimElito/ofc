import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.session import get_db
from app.models import Approval, Document, ReportProject, ReportRevision
from app.services.evidence import (
    check_snapshot_access,
    publication_checks,
    snapshot_sources,
    validate_claims,
)
from app.services.revisions import lock_report, publication_revision, record_revision

router = APIRouter()


class Transition(BaseModel):
    version: int
    resolution: str = Field(default="", max_length=4000)


@router.post("/reports/{report_id}/snapshot")
def snapshot(report_id: int, body: Transition, db=Depends(get_db)):
    report = lock_report(db, report_id, body.version)
    report.snapshot_json = json.dumps(snapshot_sources(db, report))
    report.version += 1
    record_revision(db, report)
    db.commit()
    from app.api import _project_out

    return _project_out(report)


@router.get("/reports/{report_id}/revisions")
def history(report_id: int, db=Depends(get_db)):
    if not db.get(ReportProject, report_id):
        raise HTTPException(404, "Report not found")
    rows = db.scalars(
        select(ReportRevision)
        .where(ReportRevision.report_id == report_id)
        .order_by(ReportRevision.number.desc())
    ).all()
    for row in rows:
        check_snapshot_access(db, json.loads(row.snapshot_json))
    return [
        {
            "id": r.id,
            "number": r.number,
            "author_id": r.author_id,
            "digest": r.digest,
            "title": r.title,
            "body_md": r.body_md,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/reports/{report_id}/evidence")
def evidence(report_id: int, db=Depends(get_db)):
    report = db.get(ReportProject, report_id)
    if not report:
        raise HTTPException(404, "Report not found")
    snap = json.loads(report.snapshot_json or "{}")
    check_snapshot_access(db, snap)
    return {
        "revision": report.current_revision_id,
        "version": report.version,
        "snapshot": snap,
        "validation": validate_claims(report.body_md, snap),
    }


@router.post("/reports/{report_id}/review")
def review(report_id: int, body: Transition, db=Depends(get_db)):
    report = lock_report(db, report_id, body.version)
    if report.editorial_status != "draft":
        raise HTTPException(409, "Only a draft can enter review")
    if not report.current_revision_id:
        record_revision(db, report)
    snap = json.loads(report.snapshot_json or "{}")
    check_snapshot_access(db, snap)
    result = publication_checks(report.body_md, snap)
    if not result["ok"]:
        raise HTTPException(409, result)
    report.editorial_status = "review"
    db.commit()
    return {"status": "review", "revision": report.current_revision_id}


@router.post("/reports/{report_id}/approve")
def approve(report_id: int, body: Transition, db=Depends(get_db)):
    report = lock_report(db, report_id, body.version)
    p = db.info["principal"]
    if p.role not in ("reviewer", "admin"):
        raise HTTPException(403, "Reviewer required")
    rev = db.get(ReportRevision, report.current_revision_id) if report.current_revision_id else None
    if not rev or report.editorial_status != "review":
        raise HTTPException(409, "Submit the exact revision for review first")
    if p.user_id in (report.owner_id, rev.author_id):
        raise HTTPException(403, "A different reviewer must approve confidential work")
    if not body.resolution.strip():
        raise HTTPException(400, "Record your qualitative claim review")
    snap = json.loads(rev.snapshot_json)
    check_snapshot_access(db, snap)
    checks = publication_checks(rev.body_md, snap)
    if not checks["ok"]:
        raise HTTPException(409, checks)
    db.info["editorial_transition"] = True
    db.add(Approval(revision_id=rev.id, reviewer_id=p.user_id, resolution=body.resolution))
    report.editorial_status = "approved"
    db.commit()
    return {"status": "approved", "revision": rev.id}


def publish_report(db, report_id, expected=None, role="example"):
    report = lock_report(db, report_id, expected)
    rev = publication_revision(db, report)
    doc = db.scalar(select(Document).where(Document.source_revision_id == rev.id))
    if not doc:
        doc = Document(
            title=rev.title,
            filename=f"report_{report.id}_r{rev.number}.md",
            format="markdown",
            body_md=rev.body_md,
            source_report_id=report.id,
            source_revision_id=rev.id,
            role=role,
        )
        db.add(doc)
    report.editorial_status = "published"
    db.commit()
    db.refresh(doc)
    return report, doc


@router.post("/reports/{report_id}/publish")
def publish(report_id: int, body: Transition, db=Depends(get_db)):
    report, doc = publish_report(db, report_id, body.version)
    return {
        "status": report.editorial_status,
        "revision": report.current_revision_id,
        "document_id": doc.id,
    }


class EvidenceSearch(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    mode: Literal["keyword", "hybrid"] = "keyword"


@router.get("/reports/{report_id}/revisions/{revision_id}/evidence")
def revision_evidence(
    report_id: int, revision_id: int, citation: str | None = None, db=Depends(get_db)
):
    from app.services.evidence_search import CITATION, retrieve

    if citation is not None and not CITATION.fullmatch(citation):
        raise HTTPException(422, "Invalid citation")
    return retrieve(db, report_id, revision_id, citation=citation)


@router.post("/reports/{report_id}/revisions/{revision_id}/evidence/search")
def search_revision_evidence(
    report_id: int, revision_id: int, body: EvidenceSearch, db=Depends(get_db)
):
    from app.services.evidence_search import retrieve

    if not body.query.strip():
        raise HTTPException(422, "Enter a claim to search")
    return retrieve(db, report_id, revision_id, query=body.query, mode=body.mode)
