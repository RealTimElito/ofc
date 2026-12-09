"""Exercise real filesystem pressure only on a disposable container tmpfs."""

import argparse
import json
import socket
import subprocess
from pathlib import Path

CODE = """import json
from pathlib import Path
from app.manage import migrate
from app.observability import ready
from app.db.session import get_engine
from sqlalchemy import text
from fastapi import HTTPException
migrate()
assert ready()['status']=='ready'
path=Path('/data/disposable-pressure')
with path.open('wb') as f:
 for _ in range(80):f.write(b'x'*1024*1024)
try:
 ready()
 raise AssertionError('pressure did not fail readiness')
except HTTPException as e:
 assert e.status_code==503
path.unlink()
assert ready()['status']=='ready'
with get_engine().connect() as db:assert db.execute(text('pragma integrity_check')).scalar()=='ok'
print(json.dumps({'status':'passed','filesystem':'300 MiB disposable tmpfs','allocated_pressure_mib':80,'readiness_under_pressure':503,'readiness_after_cleanup':200,'sqlite_integrity':'ok'}))
"""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--image", required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    run = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--user",
            "10001:10001",
            "--tmpfs",
            "/data:size=300m,uid=10001,gid=10001",
            "--tmpfs",
            "/tmp:size=64m",
            "--memory",
            "512m",
            "-e",
            "OFC_DATA_DIR=/data",
            args.image,
            "python",
            "-c",
            CODE,
        ],
        capture_output=True,
        text=True,
    )
    if run.returncode:
        raise RuntimeError(run.stderr)
    result = json.loads(run.stdout)
    result.update(
        host=socket.gethostname(),
        image=args.image,
        production_security_profile=False,
        reason="no-new-privileges host failure; application filesystem diagnostic only",
    )
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
