"""Disposable production-profile trial; runs on a Docker host with preloaded images.
No external model, production paths or external container ports except loopback HTTPS.
"""

import argparse
import concurrent.futures
import http.cookiejar
import json
import os
import platform
import secrets
import socket
import sqlite3
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-image", required=True)
    parser.add_argument("--ui-image", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--diagnostic-without-nnp",
        action="store_true",
        help="Diagnostic only when the host cannot start no-new-privileges containers; does not qualify production",
    )
    args = parser.parse_args()
    started = time.monotonic()
    result = {
        "host": socket.gethostname(),
        "machine": platform.machine(),
        "model": "synthetic-fixture",
        "real_model": False,
        "targets": "PROVISIONAL: 2 simultaneous jobs, 2 readers, burst 20; API p95 <2s; recovery <60s; snapshot RPO 0 committed transactions",
        "status": "failed",
        "production_security_profile": not args.diagnostic_without_nnp,
    }
    trial_root = Path.home() / "ofc-qualification-trials"
    trial_root.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="ofc-qualification-", dir=trial_root) as name:
        scratch = Path(name)
        for directory in ("data", "sources", "tls", "backups"):
            (scratch / directory).mkdir()
        (scratch / "key").write_text(secrets.token_hex(32))
        (scratch / "key").chmod(0o600)
        (scratch / "backup-key").write_text(
            __import__("base64").urlsafe_b64encode(secrets.token_bytes(32)).decode()
        )
        (scratch / "backup-key").chmod(0o600)
        with sqlite3.connect(scratch / "sources/restore.sqlite3") as source:
            source.execute("create table measurements(value int)")
            source.execute("insert into measurements values (42)")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1,DNS:localhost",
                "-keyout",
                str(scratch / "tls/server.key"),
                "-out",
                str(scratch / "tls/server.crt"),
            ],
            check=True,
            capture_output=True,
        )
        (scratch / "production.env").write_text(
            f"OFC_CORS_ORIGINS=https://127.0.0.1:{port}\nLLM_BASE_URL=http://stub:8081/v1\nOFC_ALLOWED_LLM_URLS=http://stub:8081/v1\nLLM_MODEL=synthetic-fixture\nOFC_SQLITE_ROOTS=/sources\nLLM_MAX_TOKENS=1024\n"
        )
        override = scratch / "trial.yml"
        override.write_text(f"""services:
  api:
    volumes:
      - {scratch}/backups:/backup
      - {scratch}/backup-key:/run/secrets/backup-key:ro
  stub:
    image: {args.api_image}
    user: "10001:10001"
    read_only: true
    cap_drop: [ALL]
    command: [python, /stub.py]
    healthcheck:
      test: [CMD, python, -c, "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/v1/models')"]
      interval: 5s
      timeout: 3s
      retries: 3
    volumes: [{ROOT}/scripts/stub_model.py:/stub.py:ro]
    networks: [private]
""")
        if args.diagnostic_without_nnp:
            # Compose !override replaces the inherited option, only for this disposable trial.
            text = override.read_text().replace(
                "  api:\n", "  api:\n    security_opt: !override [no-new-privileges:false]\n"
            )
            text += "  migrate:\n    security_opt: !override [no-new-privileges:false]\n  ui:\n    security_opt: !override [no-new-privileges:false]\n"
            override.write_text(text)
        env = {
            **os.environ,
            "OFC_API_IMAGE": args.api_image,
            "OFC_UI_IMAGE": args.ui_image,
            "OFC_STORAGE": str(scratch / "data"),
            "OFC_KEY_FILE": str(scratch / "key"),
            "OFC_SOURCE_ROOT": str(scratch / "sources"),
            "OFC_TLS_DIR": str(scratch / "tls"),
            "OFC_ENV_FILE": str(scratch / "production.env"),
            "OFC_HTTPS_PORT": str(port),
            "OFC_BIND_ADDRESS": "127.0.0.1",
        }
        project = "ofc-trial-" + secrets.token_hex(4)
        base = [
            "docker",
            "compose",
            "-p",
            project,
            "-f",
            str(ROOT / "compose.production.yml"),
            "-f",
            str(override),
        ]

        def compose(*cmd, check=True):
            p = subprocess.run(base + list(cmd), env=env, capture_output=True, text=True)
            if check and p.returncode:
                raise RuntimeError("Compose " + str(cmd) + " failed: " + p.stderr[-3000:])
            return p.stdout

        setup = """import os
from pathlib import Path
for p in Path('/trial').iterdir():
 if p.name in ('data','sources','backups','key','backup-key'):os.chown(p,10001,10001)
for p in Path('/trial/tls').iterdir():os.chown(p,101,101);p.chmod(0o444)
"""
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--user",
                "0",
                "-v",
                f"{scratch}:/trial",
                args.api_image,
                "python",
                "-c",
                setup,
            ],
            check=True,
            capture_output=True,
        )
        try:
            compose("--profile", "maintenance", "run", "--rm", "-T", "migrate")
            compose("--profile", "maintenance", "run", "--rm", "-T", "migrate")
            seed = """from sqlalchemy.orm import Session
from app.db.session import get_engine
from app.models import User,Project,Membership
from app.auth import hasher
with Session(get_engine()) as db:
 db.add(Project(id=2,name='Synthetic'))
 for i,name in enumerate(('admin','author','reviewer'),1):db.add(User(id=i,username=name,password_hash=hasher.hash('synthetic-password-'+name),admin=name=='admin'))
 db.commit()
 for i,role in ((2,'author'),(3,'reviewer')):db.add(Membership(user_id=i,project_id=2,role=role))
 db.commit()
"""
            compose("run", "--rm", "-T", "--no-deps", "api", "python", "-c", seed)
            compose("up", "-d", "--wait", "--wait-timeout", "90", "stub", "api", "ui")
            jar = http.cookiejar.CookieJar()
            context = ssl.create_default_context(cafile=str(scratch / "tls/server.crt"))
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPCookieProcessor(jar),
                urllib.request.HTTPSHandler(context=context),
            )
            origin = f"https://127.0.0.1:{port}"

            def request(path, body=None, method=None, raw=False, content_type="application/json"):
                headers = {"Origin": origin}
                csrf = next((x.value for x in jar if x.name == "ofc_csrf"), None)
                if csrf:
                    headers["X-CSRF-Token"] = csrf
                if body is not None:
                    headers["Content-Type"] = content_type
                payload = (
                    body
                    if isinstance(body, bytes)
                    else json.dumps(body).encode()
                    if body is not None
                    else None
                )
                req = urllib.request.Request(
                    origin + "/api" + path, data=payload, headers=headers, method=method
                )
                with opener.open(req, timeout=30) as response:
                    data = response.read()
                    return data if raw else json.loads(data)

            def login(user):
                jar.clear()
                request("/auth/login", {"username": user, "password": "synthetic-password-" + user})
                request("/auth/project/2", {}, "POST")

            result["ready"] = request("/ready")
            login("admin")
            connector = request(
                "/db/connections",
                {"name": "restore-fixture", "dialect": "sqlite", "dsn": "/sources/restore.sqlite3"},
            )
            query = request(
                "/db/queries",
                {
                    "connection_id": connector["id"],
                    "name": "restore-fixture",
                    "purpose": "results",
                    "sql_text": "select value from measurements",
                },
            )
            assert (
                request(f"/db/queries/{query['id']}/preview", {}, "POST")["rows"][0]["value"] == 42
            )
            login("author")
            boundary = "ofcsyntheticboundary"
            data = (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="synthetic.txt"\r\nContent-Type: text/plain\r\n\r\nWidgets 42 count in 2026-Q4.\r\n--{boundary}--\r\n'
            ).encode()
            file = request("/files", data, content_type=f"multipart/form-data; boundary={boundary}")
            reports = [
                request(
                    "/reports",
                    {
                        "title": "Synthetic " + str(i),
                        "file_ids": [file["id"]],
                        "use_all_examples": False,
                    },
                )
                for i in range(2)
            ]
            generation_started = time.monotonic()
            for report in reports:
                request(
                    f"/reports/{report['id']}/generate", {"stage": "full", "with_critique": False}
                )
            for _ in range(100):
                if all(
                    not request(f"/reports/{r['id']}/generate-status")["active"] for r in reports
                ):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Synthetic generations did not finish")
            result["two_generation_seconds"] = round(time.monotonic() - generation_started, 3)
            for r in reports:
                report = request(f"/reports/{r['id']}")
                assert report["version"] == 2 and "42" in report["body_md"], report
                request(f"/reports/{r['id']}/review", {"version": report["version"]})
            login("reviewer")
            for r in reports:
                request(
                    f"/reports/{r['id']}/approve",
                    {
                        "version": 2,
                        "resolution": "Synthetic numeric source manually matched for fixture.",
                    },
                )
                for fmt in ("md", "html", "docx"):
                    blob = request(f"/reports/{r['id']}/export.{fmt}", raw=True)
                    assert blob
            login("author")
            for r in reports:
                request(f"/reports/{r['id']}/publish", {"version": 2})

            def read(_):
                start = time.monotonic()
                request("/reports")
                return time.monotonic() - start

            for label, workers, count in [("steady", 2, 100), ("burst", 20, 100)]:
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                    sample = sorted(pool.map(read, range(count)))
                result[label] = {
                    "requests": count,
                    "concurrency": workers,
                    "p50_ms": round(sample[count // 2] * 1000, 2),
                    "p95_ms": round(sample[int(count * 0.95) - 1] * 1000, 2),
                    "p99_ms": round(sample[int(count * 0.99) - 1] * 1000, 2),
                    "errors": 0,
                }
                assert sample[int(count * 0.95) - 1] < 2
            ids = compose("ps", "-q").split()
            result["container_stats"] = subprocess.check_output(
                ["docker", "stats", "--no-stream", "--format", "{{json .}}", *ids], text=True
            ).splitlines()
            result["backup"] = json.loads(
                compose(
                    "exec",
                    "-T",
                    "api",
                    "python",
                    "-m",
                    "app.operations",
                    "backup",
                    "/backup/synthetic.ofcb",
                    "--key-file",
                    "/run/secrets/backup-key",
                )
            )
            recovery_start = time.monotonic()
            compose("restart", "api")
            for _ in range(100):
                try:
                    if request("/ready")["status"] == "ready":
                        break
                except (OSError, urllib.error.URLError):
                    pass
                time.sleep(0.2)
            assert request("/reports")[0]["editorial_status"] == "published"
            result["restart_seconds"] = round(time.monotonic() - recovery_start, 3)
            login("admin")
            result["metrics"] = request("/admin/metrics")
            result["private_networks"] = json.loads(compose("config", "--format", "json"))[
                "networks"
            ]
            egress = compose(
                "exec",
                "-T",
                "api",
                "python",
                "-c",
                "import socket; s=socket.socket();s.settimeout(1);print(s.connect_ex(('1.1.1.1',443)))",
            )
            assert int(egress.strip()) != 0
            result["internet_egress_denied"] = True
            # Restore authenticated data into a fresh filesystem, then mount it at /data.
            result["restore"] = json.loads(
                compose(
                    "exec",
                    "-T",
                    "api",
                    "python",
                    "-m",
                    "app.operations",
                    "restore",
                    "/backup/synthetic.ofcb",
                    "--key-file",
                    "/run/secrets/backup-key",
                    "--destination",
                    "/backup/restored",
                    "--runtime-root",
                    "/data",
                )
            )
            restore_started = time.monotonic()
            compose("down")
            env["OFC_STORAGE"] = str(scratch / "backups/restored")
            compose("--profile", "maintenance", "run", "--rm", "-T", "migrate")
            compose("up", "-d", "--wait", "--wait-timeout", "90", "stub", "api", "ui")
            login("reviewer")
            for r in reports:
                restored = request(f"/reports/{r['id']}")
                assert restored["editorial_status"] == "published" and restored["version"] == 2
                assert b"42" in request(f"/reports/{r['id']}/export.md", raw=True)
                assert (
                    request(f"/reports/{r['id']}/evidence")["snapshot"]["sources"][0]["citation"]
                    == "S1"
                )
            login("admin")
            assert (
                request(f"/db/queries/{query['id']}/preview", {}, "POST")["rows"][0]["value"] == 42
            )
            result["restored_connector_decrypted"] = True
            result["fresh_instance_restore_seconds"] = round(time.monotonic() - restore_started, 3)

            assert result["restart_seconds"] < 60
            assert result["fresh_instance_restore_seconds"] < 60
            result["status"] = "passed"
        finally:
            result["seconds"] = round(time.monotonic() - started, 3)
            args.output.parent.mkdir(exist_ok=True, parents=True)
            args.output.write_text(json.dumps(result, indent=2) + "\n")
            compose("down", "--volumes", "--remove-orphans", check=False)
            # Files created by container UIDs belong only to this disposable directory.
            subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--user",
                    "0",
                    "-v",
                    f"{scratch}:/trial",
                    args.api_image,
                    "python",
                    "-c",
                    'import os\nfor root,dirs,files in os.walk("/trial"):\n os.chown(root,'
                    + str(os.getuid())
                    + ","
                    + str(os.getgid())
                    + ")\n for name in files:os.chown(os.path.join(root,name),"
                    + str(os.getuid())
                    + ","
                    + str(os.getgid())
                    + ")",
                ],
                capture_output=True,
            )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
