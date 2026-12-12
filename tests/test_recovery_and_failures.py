import json
import os
import subprocess
import sys
import time
from unittest.mock import patch

import httpx
import pytest
from app.config import get_settings
from app.db.session import get_engine
from app.models import DbConnection, GenerationJob, ReportProject
from app.services.crypto import decrypt_secret, encrypt_secret, rotate_credentials
from app.services.llm import LlmClient, config_from_settings
from conftest import login
from sqlalchemy.orm import Session
from test_publication_jobs import create_report


def test_rotation_retains_old_key_recovery(app_env, tmp_path):
    from cryptography.fernet import Fernet

    old = encrypt_secret("synthetic-credential")
    with Session(get_engine()) as db:
        db.add(DbConnection(workspace_id=2, name="rotation", dialect="sqlite", dsn_enc=old))
        db.commit()
        settings = get_settings()
        import base64
        import hashlib

        old_key = base64.urlsafe_b64encode(
            hashlib.sha256(settings.ofc_secret_key.encode()).digest()
        ).decode()
        keyring = tmp_path / "keyring"
        keyring.write_text(
            json.dumps(
                {"primary": old_key, "new": Fernet.generate_key().decode(), "legacy": old_key}
            )
        )
        keyring.chmod(0o600)
        settings.ofc_keyring_file = str(keyring)
        settings.ofc_key_id = "new"
        rotate_credentials(db)
        token = db.query(DbConnection).one().dsn_enc
        assert token.startswith("new:") and decrypt_secret(token) == "synthetic-credential"
        assert decrypt_secret(old) == "synthetic-credential"


def test_process_death_expires_lease_preserves_body(app_env):
    c, _ = app_env
    login(c, "author")
    report = create_report(c)
    code = """import asyncio, time
from app.services import generate_jobs as jobs
from app.services.llm import LlmClient
from app.db.session import get_engine
from app.security import principal_for
from sqlalchemy.orm import Session
jobs.LEASE_SECONDS=1
async def slow(self,*args,**kwargs):
 print('MODEL_STAGE_ENTERED',flush=True)
 await asyncio.sleep(60)
LlmClient.chat=slow
async def run():
 with Session(get_engine()) as db:p=principal_for(db,2,2)
 assert jobs.start_generate(REPORT_ID,'full',with_critique=False,principal=p)
 await asyncio.sleep(60)
asyncio.run(run())
""".replace("REPORT_ID", str(report["id"]))
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": "backend"},
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        import select

        ready, _, _ = select.select([proc.stdout], [], [], 10)
        assert ready and proc.stdout.readline().strip() == "MODEL_STAGE_ENTERED"
        from app.services.generate_jobs import sweep_stale_jobs_on_startup

        assert sweep_stale_jobs_on_startup() == 0
        proc.kill()
        proc.wait(timeout=5)
        time.sleep(1.2)
        assert sweep_stale_jobs_on_startup() == 1
        assert sweep_stale_jobs_on_startup() == 0
        with Session(get_engine()) as db:
            job = db.query(GenerationJob).one()
            assert (job.status, job.outcome) == ("failed", "lease_expired")
            assert db.get(ReportProject, report["id"]).version == 1
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": "truncated"}, "finish_reason": "length"}]},
    ],
)
async def test_invalid_completion_is_explicit(payload):
    client = LlmClient(config_from_settings())

    async def reply(*args, **kwargs):
        return httpx.Response(
            200,
            json=payload,
            request=httpx.Request("POST", "http://127.0.0.1:9/v1/chat/completions"),
        )

    with patch.object(client, "_post_with_cancel", reply):
        with pytest.raises(RuntimeError, match="Invalid, empty or truncated"):
            await client.chat("synthetic")


def test_legacy_assignment_requires_complete_graph(app_env):
    from app.legacy import assign

    c, _ = app_env
    with Session(get_engine()) as db:
        f = __import__("app.models", fromlist=["UploadedFile"]).UploadedFile(
            workspace_id=1, original_name="old.txt", stored_path="/missing", size_bytes=1
        )
        db.add(f)
        db.flush()
        r = ReportProject(workspace_id=1, title="Quarantined", file_ids_json=json.dumps([f.id]))
        db.add(r)
        db.commit()
        rid, fid = r.id, f.id
    manifest = {"project_id": 2, "owner_id": 2, "rows": {"reports": [rid]}}
    with Session(get_engine()) as db:
        with pytest.raises(ValueError, match="every referenced"):
            assign(db, manifest, apply=True)
    manifest["rows"]["files"] = [fid]
    with Session(get_engine()) as db:
        assert not assign(db, manifest)["applied"]
    with Session(get_engine()) as db:
        assert db.get(ReportProject, rid).workspace_id == 1
    with Session(get_engine()) as db:
        assert assign(db, manifest, apply=True)["applied"]
    with Session(get_engine()) as db:
        report = db.get(ReportProject, rid)
        assert (report.workspace_id, report.owner_id) == (2, 2)
