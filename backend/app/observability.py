"""Restricted operational metrics, with no report or credential content."""

import os
import shutil

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import SCHEMA_VERSION, get_engine
from app.models import GenerationJob
from app.services.model_metrics import snapshot

router = APIRouter()


@router.get("/ready")
def ready():
    s = get_settings()
    with Session(get_engine()) as db:
        if db.execute(text("select version_num from alembic_version")).scalar() != SCHEMA_VERSION:
            raise HTTPException(503, "Schema unavailable")
    disk = shutil.disk_usage(s.ofc_data_dir)
    if disk.free < 256 * 1024 * 1024:
        raise HTTPException(503, "Storage capacity low")
    return {
        "status": "ready",
        "schema": SCHEMA_VERSION,
        "version": "0.2.0",
        "commit": os.environ.get("OFC_COMMIT", "development"),
    }


@router.get("/admin/metrics")
def metrics(request: Request):
    s = get_settings()
    disk = shutil.disk_usage(s.ofc_data_dir)
    with Session(get_engine()) as db:
        jobs = dict(
            db.execute(
                select(GenerationJob.status, func.count()).group_by(GenerationJob.status)
            ).all()
        )
        oldest = db.scalar(
            select(func.min(GenerationJob.created_at)).where(GenerationJob.status == "running")
        )
    return {
        "version": "0.2.0",
        "commit": os.environ.get("OFC_COMMIT", "development"),
        "db_bytes": s.db_path.stat().st_size,
        "disk_free_bytes": disk.free,
        "disk_used_ratio": disk.used / disk.total,
        "jobs": jobs,
        "oldest_running_created_at": oldest,
        "llm": snapshot(),
        "llm_availability": "probe using /api/llm/ping-default",
        "tokens": {
            "reported": None,
            "estimate_method": "UTF-8 byte upper bound plus 256 framing tokens",
        },
        "limits": {"query_concurrency_per_process": 2, "upload_bytes": s.ofc_max_upload_bytes},
    }
