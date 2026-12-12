import asyncio
import time
from unittest.mock import patch

from app.db.session import get_engine
from app.models import GenerationJob
from conftest import login
from sqlalchemy import select
from sqlalchemy.orm import Session


def create_report(c):
    upload = c.post(
        "/api/files", files={"file": ("same.txt", b"Widgets 42 count in 2026-Q4.", "text/plain")}
    )
    assert upload.status_code == 200, upload.text
    r = c.post(
        "/api/reports",
        json={
            "title": "Synthetic report",
            "file_ids": [upload.json()["id"]],
            "use_all_examples": False,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def wait_job(c, rid):
    for _ in range(150):
        if not c.get(f"/api/reports/{rid}/generate-status").json()["active"]:
            return
        time.sleep(0.025)
    raise AssertionError("job did not terminate")


def test_immutable_review_and_exports(app_env):
    c, _ = app_env
    login(c, "author")
    r = create_report(c)
    rid = r["id"]
    r = c.post(f"/api/reports/{rid}/snapshot", json={"version": r["version"]})
    assert r.status_code == 200, r.text
    r = r.json()
    r = c.patch(
        f"/api/reports/{rid}",
        json={
            "version": r["version"],
            "body_md": "## Key results\n\nWidgets 42 count in 2026-Q4. [S1]",
        },
    ).json()
    assert c.get(f"/api/reports/{rid}/export.md").status_code == 409
    assert c.post(f"/api/reports/{rid}/review", json={"version": r["version"]}).status_code == 200
    assert (
        c.post(
            f"/api/reports/{rid}/approve", json={"version": r["version"], "resolution": "Reviewed"}
        ).status_code
        == 403
    )
    login(c, "reviewer")
    resp = c.post(
        f"/api/reports/{rid}/approve",
        json={
            "version": r["version"],
            "resolution": "Checked qualitative claims against frozen source.",
        },
    )
    assert resp.status_code == 200, resp.text
    for ext in ("md", "html", "docx"):
        exported = c.get(f"/api/reports/{rid}/export.{ext}")
        assert exported.status_code == 200, exported.text[:200]
    login(c, "author")
    pub = c.post(f"/api/reports/{rid}/publish", json={"version": r["version"]})
    assert pub.status_code == 200, pub.text
    assert (
        c.post(f"/api/reports/{rid}/publish", json={"version": r["version"]}).json()["document_id"]
        == pub.json()["document_id"]
    )
    edited = c.patch(
        f"/api/reports/{rid}", json={"version": r["version"], "body_md": "Edited 999 units."}
    )
    assert edited.status_code == 200, edited.text
    assert c.get(f"/api/reports/{rid}/export.md").status_code == 409
    assert (
        c.patch(
            f"/api/reports/{rid}", json={"version": r["version"], "body_md": "stale"}
        ).status_code
        == 409
    )
    assert len(c.get(f"/api/reports/{rid}/revisions").json()) == 4


def test_generation_fences_human_edit(app_env):
    from app.services.llm import LlmClient

    c, _ = app_env
    login(c, "author")
    r = create_report(c)
    rid = r["id"]

    async def slow(self, prompt, **kw):
        await asyncio.sleep(0.2)
        return "## Key results\n\nWidgets 42 count in 2026-Q4. [S1]"

    with patch.object(LlmClient, "chat", slow):
        result = c.post(f"/api/reports/{rid}/generate", json={"stage": "full"})
        assert result.status_code == 200, result.text
        assert c.post(f"/api/reports/{rid}/generate", json={"stage": "full"}).status_code == 409
        edit = c.patch(
            f"/api/reports/{rid}", json={"version": r["version"], "body_md": "Human edit survives"}
        )
        assert edit.status_code == 200, edit.text
        wait_job(c, rid)
    assert c.get(f"/api/reports/{rid}").json()["body_md"] == "Human edit survives"
    with Session(get_engine()) as db:
        assert db.scalar(select(GenerationJob)).status == "cancelled"


def test_full_generation_and_cancel(app_env):
    from app.services.llm import LlmClient

    c, _ = app_env
    login(c, "author")
    r = create_report(c)
    rid = r["id"]

    async def stub(self, prompt, **kw):
        return "## Key results\n\nWidgets 42 count in 2026-Q4. [S1]"

    with patch.object(LlmClient, "chat", stub):
        assert c.post(f"/api/reports/{rid}/generate", json={"stage": "full"}).status_code == 200
        wait_job(c, rid)
    result = c.get(f"/api/reports/{rid}").json()
    with Session(get_engine()) as db:
        job = db.scalar(select(GenerationJob))
        assert job.status == "succeeded", job.outcome
    assert result["version"] == 2
    assert "42" in result["body_md"]

    async def slow(self, prompt, **kw):
        while not kw["cancel_check"]():
            await asyncio.sleep(0.01)
        from app.services.llm import LlmCancelled

        raise LlmCancelled()

    with patch.object(LlmClient, "chat", slow):
        c.post(f"/api/reports/{rid}/generate", json={"stage": "full"})
        assert c.post(f"/api/reports/{rid}/cancel").status_code == 200
        wait_job(c, rid)
    assert c.get(f"/api/reports/{rid}").json()["body_md"] == result["body_md"]


def test_healthy_other_worker_is_not_orphan(app_env):
    from app.services.generate_jobs import sweep_stale_jobs_on_startup

    c, _ = app_env
    login(c, "author")
    r = create_report(c)
    with Session(get_engine()) as db:
        db.add(
            GenerationJob(
                id="healthy",
                report_id=r["id"],
                workspace_id=2,
                actor_id=2,
                requested_version=1,
                requested_stage="full",
                stage="drafting",
                owner="another-process",
                lease_until=time.time() + 30,
                status="running",
            )
        )
        db.commit()
    assert sweep_stale_jobs_on_startup() == 0
    with Session(get_engine()) as db:
        job = db.get(GenerationJob, "healthy")
        job.lease_until = time.time() - 1
        db.commit()
    assert sweep_stale_jobs_on_startup() == 1


def test_global_generation_capacity_is_durable(app_env):
    c, _ = app_env
    login(c, "author")
    reports = [create_report(c) for _ in range(3)]
    with Session(get_engine()) as db:
        for i, report in enumerate(reports[:2]):
            db.add(
                GenerationJob(
                    id=f"capacity-{i}",
                    report_id=report["id"],
                    workspace_id=2,
                    actor_id=2,
                    requested_version=1,
                    requested_stage="full",
                    stage="drafting",
                    owner="other-worker",
                    lease_until=time.time() + 30,
                    status="running",
                )
            )
        db.commit()
    result = c.post(f"/api/reports/{reports[2]['id']}/generate", json={"stage": "full"})
    assert result.status_code == 409 and "capacity" in result.text
