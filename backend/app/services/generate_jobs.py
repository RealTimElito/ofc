"""Durable leases; pipeline checkpoints cannot write the human's mutable draft.

A worker owns a detached working copy. Only a fenced final transaction installs
its output as a new immutable revision. Cancellation and ownership are persisted.
"""

import asyncio
import json
import time
import uuid

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models import GenerationJob, ReportProject
from app.security import ScopedSession, principal_for
from app.services.evidence import check_snapshot_access, snapshot_sources
from app.services.pipeline import GenerationCancelled, ReportPipeline
from app.services.revisions import record_revision

ACTIVE_STATUSES = frozenset(
    {"queued", "style_notes", "outlining", "drafting", "critiquing", "revising"}
)
_OWNER = str(uuid.uuid4())
LEASE_SECONDS = 30
_jobs = {}


def sweep_stale_jobs_on_startup():
    with Session(get_engine()) as db:
        db.execute(text("BEGIN IMMEDIATE"))
        rows = db.scalars(
            select(GenerationJob).where(
                GenerationJob.status == "running", GenerationJob.lease_until < time.time()
            )
        ).all()
        for job in rows:
            job.status = "cancelled" if job.cancel else "failed"
            job.outcome = "lease_expired"
            report = db.get(ReportProject, job.report_id)
            if report and report.version == job.requested_version:
                report.status = job.status
        db.commit()
        return len(rows)


def is_job_active(report_id):
    with Session(get_engine()) as db:
        return (
            db.scalar(
                select(GenerationJob.id).where(
                    GenerationJob.report_id == report_id,
                    GenerationJob.status == "running",
                    GenerationJob.lease_until >= time.time(),
                )
            )
            is not None
        )


def reconcile_report_job(db, report_id):
    sweep_stale_jobs_on_startup()
    report = db.get(ReportProject, report_id)
    return report.status if report else None


def request_cancel(report_id):
    with Session(get_engine()) as db:
        result = db.execute(
            update(GenerationJob)
            .where(GenerationJob.report_id == report_id, GenerationJob.status == "running")
            .values(cancel=True)
        )
        db.commit()
        return bool(result.rowcount)


def job_snapshot(report_id, db=None):
    sweep_stale_jobs_on_startup()
    with Session(get_engine()) as session:
        job = session.scalar(
            select(GenerationJob)
            .where(GenerationJob.report_id == report_id)
            .order_by(GenerationJob.created_at.desc(), GenerationJob.id.desc())
        )
        return {
            "active": bool(job and job.status == "running"),
            "cancel_requested": bool(job and job.cancel),
            "status": job.stage if job and job.status == "running" else None,
            "job_id": job.id if job else None,
        }


def _valid(job_id, owner):
    with Session(get_engine()) as db:
        job = db.get(GenerationJob, job_id)
        if (
            not job
            or job.owner != owner
            or job.status != "running"
            or job.cancel
            or job.lease_until < time.time()
        ):
            return False
        report = db.get(ReportProject, job.report_id)
        if not report or report.version != job.requested_version:
            return False
        try:
            principal_for(db, job.actor_id, job.workspace_id)
        except Exception:
            return False
        return True


class WorkerSession(ScopedSession):
    def commit(self):
        if not _valid(self.info["job_id"], self.info["owner"]):
            self.rollback()
            raise GenerationCancelled("ownership or revision changed")
        super().commit()


async def _run_job(job_id, principal, stage, with_critique):
    report_id = None
    working = None
    stop = asyncio.Event()

    async def heartbeat():
        while not stop.is_set():
            with Session(get_engine()) as db:
                db.execute(
                    update(GenerationJob)
                    .where(
                        GenerationJob.id == job_id,
                        GenerationJob.owner == _OWNER,
                        GenerationJob.status == "running",
                        GenerationJob.lease_until >= time.time(),
                    )
                    .values(
                        lease_until=time.time() + LEASE_SECONDS,
                        stage=working.status if working else "queued",
                    )
                )
                db.commit()
            try:
                await asyncio.wait_for(stop.wait(), 5)
            except TimeoutError:
                pass

    heart = asyncio.create_task(heartbeat())
    outcome = "failed"
    reason = "generation_failed"
    try:
        with WorkerSession(bind=get_engine(), principal=principal, autoflush=False) as db:
            db.info.update(job_id=job_id, owner=_OWNER)
            with Session(get_engine()) as raw:
                job = raw.get(GenerationJob, job_id)
                report_id = job.report_id
            working = db.get(ReportProject, report_id)
            snapshot = await asyncio.to_thread(snapshot_sources, db, working)
            working.snapshot_json = json.dumps(snapshot)
            db.expunge(working)  # all stages operate on a private candidate

            def cancelled():
                if not _valid(job_id, _OWNER):
                    return True
                try:
                    check_snapshot_access(db, snapshot)
                except Exception:
                    return True
                return False

            pipe = ReportPipeline(db, working, cancel_check=cancelled, pack=snapshot["pack"])
            if stage == "full":
                await pipe.run_full(with_critique=with_critique)
            elif stage == "style_notes":
                await pipe.run_style_notes(force=True)
            else:
                await getattr(pipe, "run_" + stage)()
            if cancelled():
                raise GenerationCancelled("cancelled")
            # Keep status/runs in the job; install all report output in one transaction.
            db.rollback()
            db.execute(text("BEGIN IMMEDIATE"))
            if not _valid(job_id, _OWNER):
                raise GenerationCancelled("fence lost")
            report = db.get(ReportProject, report_id)
            for attr in (
                "body_md",
                "outline_md",
                "critique_md",
                "style_notes_md",
                "style_notes_key",
                "snapshot_json",
                "status",
            ):
                setattr(report, attr, getattr(working, attr))
            report.version += 1
            record_revision(db, report)
            # Fence checked while writer lock held; commit must not re-test the incremented version.
            durable = db.get(GenerationJob, job_id)
            durable.status = "succeeded"
            durable.outcome = "complete"
            Session.commit(db)
            outcome = "succeeded"
            reason = "complete"
    except (GenerationCancelled, asyncio.CancelledError):
        outcome = "cancelled"
        reason = "cancelled_or_fenced"
    except Exception:
        outcome = "failed"
        reason = "generation_failed"
    finally:
        stop.set()
        await heart
        with Session(get_engine()) as db:
            db.execute(text("BEGIN IMMEDIATE"))
            job = db.get(GenerationJob, job_id)
            if job and job.owner == _OWNER and job.status == "running":
                job.status = outcome
                job.outcome = reason
                report = db.get(ReportProject, job.report_id)
                if report and report.version == job.requested_version:
                    report.status = outcome
                db.commit()
        _jobs.pop(job_id, None)


def start_generate(report_id, stage, *, with_critique, principal):
    sweep_stale_jobs_on_startup()
    with Session(get_engine()) as db:
        db.execute(text("BEGIN IMMEDIATE"))
        principal_for(db, principal.user_id, principal.project_id)
        report = db.get(ReportProject, report_id)
        if not report or report.workspace_id != principal.project_id:
            return False
        from app.config import get_settings

        if (
            db.scalar(
                select(func.count())
                .select_from(GenerationJob)
                .where(GenerationJob.status == "running")
            )
            >= get_settings().ofc_max_active_jobs
        ):
            return False
        job = GenerationJob(
            id=str(uuid.uuid4()),
            report_id=report_id,
            workspace_id=principal.project_id,
            actor_id=principal.user_id,
            requested_version=report.version,
            requested_stage=stage,
            stage="queued",
            owner=_OWNER,
            lease_until=time.time() + LEASE_SECONDS,
        )
        db.add(job)
        report.status = "queued"
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return False
        job_id = job.id
    _jobs[job_id] = asyncio.create_task(_run_job(job_id, principal, stage, with_critique))
    return True
