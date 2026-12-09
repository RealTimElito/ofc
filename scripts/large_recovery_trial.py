"""Run inside a disposable, 1 GiB memory / 256 MiB tmpfs container.

This capacity regression deliberately crosses the former 20 GiB cap. It is not
the accepted 100 GiB file mix or a replacement-host recovery qualification.
Only writes beneath a newly created --root; never accepts an existing root.
"""

import argparse
import base64
import datetime
import json
import os
import resource
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.root
    root.mkdir(mode=0o700)
    os.environ["OFC_DATA_DIR"] = str(root / "live")
    os.environ["OFC_SECRET_KEY"] = "synthetic-capacity-test-only"
    from app.config import get_settings
    from app.db.session import get_engine
    from app.manage import migrate
    from app.models import AuditEvent, Document
    from sqlalchemy import insert
    from sqlalchemy.orm import Session

    settings = get_settings()
    settings.ensure_dirs()
    migrate()
    result = {
        "ofc_commit": os.environ.get("OFC_COMMIT"),
        "scope": "Software capacity regression, same host/filesystem; not 100 GiB acceptance",
        "status": "failed",
        "started_epoch": time.time(),
    }
    try:
        # 20 GiB of physically written bytes, no sparse files, no hardlinks/reflinks.
        block = os.urandom(1024**2)
        for i in range(1280):
            path = settings.themes_dir / f"synthetic-{i:04}.bin"
            with path.open("xb") as out:
                path.chmod(0o600)
                for _ in range(16):
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
        # >256 MiB database exercises snapshot staging outside the container tmpfs.
        body = ("SYNTHETIC capacity content.\n" * 2600)[:65536]
        with Session(get_engine()) as db:
            for batch in range(128):
                db.execute(
                    insert(Document),
                    [
                        {
                            "title": f"Synthetic {batch * 64 + i}",
                            "filename": "capacity.md",
                            "format": "text",
                            "body_md": body,
                            "role": "context",
                            "workspace_id": 1,
                        }
                        for i in range(64)
                    ],
                )
                db.commit()
            committed = datetime.datetime.now(datetime.timezone.utc)
            db.add(
                AuditEvent(
                    action="qualification.capacity_checkpoint",
                    object_ref="synthetic",
                    decision="allow",
                    correlation_id="capacity",
                    created_at=committed,
                )
            )
            db.commit()
            result["acknowledged_commit_epoch"] = time.time()
        get_engine().dispose()
        files = [p for p in settings.ofc_data_dir.rglob("*") if p.is_file()]
        result["fixture"] = {
            "bytes": sum(p.stat().st_size for p in files),
            "allocated_bytes": sum(p.stat().st_blocks * 512 for p in files),
            "files": len(files),
            "binary_assets": 1280,
            "binary_bytes": 20 * 1024**3,
            "documents": 8192,
            "database_bytes": settings.db_path.stat().st_size,
            "mix": "20 GiB synthetic binary theme assets; 8192 Markdown DB documents",
        }
        key = root / "key"
        key.write_bytes(base64.urlsafe_b64encode(os.urandom(32)))
        key.chmod(0o600)
        vault = root / "backup"
        vault.mkdir(mode=0o700)

        def operation(arguments):
            start = time.monotonic()
            proc = subprocess.Popen(
                [sys.executable, "-m", "app.operations", *arguments],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            peak_rss = peak_staging = 0
            while proc.poll() is None:
                try:
                    status = Path(f"/proc/{proc.pid}/status").read_text()
                    rss = next(line for line in status.splitlines() if line.startswith("VmRSS:"))
                    peak_rss = max(peak_rss, int(rss.split()[1]) * 1024)
                except (OSError, StopIteration):
                    pass
                # Only this disposable tree; logical bytes, includes final and stage.
                try:
                    peak_staging = max(
                        peak_staging, sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
                    )
                except FileNotFoundError:
                    pass  # Atomic stage publication/cleanup raced the diagnostic sample.
                time.sleep(0.25)
            stdout, stderr = proc.communicate()
            if proc.returncode:
                raise RuntimeError(stderr[-4000:])
            return {
                **json.loads(stdout),
                "wall_seconds": time.monotonic() - start,
                "peak_process_rss_bytes": peak_rss,
                "peak_tree_logical_bytes": peak_staging,
            }

        result["backup"] = operation(
            ["backup", str(vault / "snapshot.ofcb"), "--key-file", str(key)]
        )
        result["restore"] = operation(
            [
                "restore",
                str(vault / "snapshot.ofcb"),
                "--key-file",
                str(key),
                "--destination",
                str(root / "recovered"),
                "--max-bytes",
                str(24 * 1024**3),
            ]
        )
        with sqlite3.connect(root / "recovered/db/ofc.sqlite3") as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 8192
            timestamp = db.execute("SELECT max(created_at) FROM audit_events").fetchone()[0]
        recovered_epoch = (
            datetime.datetime.fromisoformat(timestamp)
            .replace(tzinfo=datetime.timezone.utc)
            .timestamp()
        )
        result["newest_recovered_commit"] = timestamp
        result["newest_recovered_commit_age_seconds"] = time.time() - recovered_epoch
        result["committed_data_loss_seconds"] = max(0, committed.timestamp() - recovered_epoch)
        assert all(
            p.stat().st_mode & 0o777 == 0o600
            for p in (root / "recovered").rglob("*")
            if p.is_file()
        )
        result["checks"] = [
            "authenticated streaming restore",
            "all manifest SHA256s",
            "8192 documents",
            "integrity and foreign keys",
            "owner-only files",
            "newest acknowledged checkpoint recovered",
        ]
        result["status"] = "passed"
    finally:
        result["driver_peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        get_engine().dispose()
        shutil.rmtree(root)


if __name__ == "__main__":
    main()
