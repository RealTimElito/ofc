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
    parser.add_argument("--snap-entrypoint-nnp", action="store_true")
    parser.add_argument("--extended-recovery", action="store_true")
    parser.add_argument("--editor-latency", action="store_true")
    parser.add_argument(
        "--trace-latency", action="store_true", help="Diagnostic instrumentation only"
    )
    parser.add_argument("--latency-only", action="store_true")
    parser.add_argument("--crash-restart", action="store_true")
    parser.add_argument("--previous-api-image")
    parser.add_argument("--previous-ui-image")
    parser.add_argument("--bind-address", default="127.0.0.1")
    parser.add_argument("--lan-probe-host", help="SSH host on the intended client LAN")
    parser.add_argument("--trial-root", type=Path, default=Path.home() / "ofc-qualification-trials")
    parser.add_argument("--backup-root", type=Path, default=Path.home() / "ofc-recovery-vault")
    args = parser.parse_args()
    if args.snap_entrypoint_nnp and args.diagnostic_without_nnp:
        parser.error("Entrypoint NNP cannot combine with the diagnostic override")
    runtime_root = "/data"
    source_root = "/sources"
    started = time.monotonic()
    result = {
        "host": socket.gethostname(),
        "machine": platform.machine(),
        "model": "synthetic-fixture",
        "real_model": False,
        "targets": "Legacy diagnostic envelope, not the accepted production workload (see OPERATOR_DECISIONS.md): 2 simultaneous jobs, 2 readers, burst 20; API p95 <2s; recovery <60s; snapshot RPO 0 committed transactions",
        "status": "failed",
        "production_security_profile": not (
            args.diagnostic_without_nnp or args.snap_entrypoint_nnp
        ),
        "effective_workload_nnp_required": not args.diagnostic_without_nnp,
    }
    trial_root = args.trial_root
    args.backup_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    trial_root.mkdir(exist_ok=True, mode=0o700)
    with (
        tempfile.TemporaryDirectory(prefix="ofc-qualification-", dir=trial_root) as name,
        tempfile.TemporaryDirectory(prefix="ofc-vault-", dir=args.backup_root) as vault_name,
    ):
        vault = Path(vault_name)
        scratch = Path(name)
        for directory in ("data", "database", "sources", "tls", "backups"):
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
                f"subjectAltName=IP:127.0.0.1,IP:{args.bind_address},DNS:localhost",
                "-keyout",
                str(scratch / "tls/server.key"),
                "-out",
                str(scratch / "tls/server.crt"),
            ],
            check=True,
            capture_output=True,
        )
        (scratch / "production.env").write_text(
            f"OFC_CORS_ORIGINS=https://{args.bind_address}:{port}\nLLM_BASE_URL=http://stub:8081/v1\nOFC_ALLOWED_LLM_URLS=http://stub:8081/v1\nLLM_MODEL=synthetic-fixture\nOFC_SQLITE_ROOTS=/sources\nLLM_MAX_TOKENS=1024\n"
        )
        override = scratch / "trial.yml"
        probe = "    command: [python, /latency_probe.py]\n" if args.trace_latency else ""
        probe_mount = (
            f"      - {ROOT}/scripts/latency_probe.py:/latency_probe.py:ro\n"
            if args.trace_latency
            else ""
        )
        override.write_text(f"""services:
  api:
{probe}    volumes:
{probe_mount}      - {vault}:/backup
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
            "OFC_DATABASE_STORAGE": str(scratch / "database"),
            "OFC_KEY_FILE": str(scratch / "key"),
            "OFC_SOURCE_ROOT": str(scratch / "sources"),
            "OFC_TLS_DIR": str(scratch / "tls"),
            "OFC_ENV_FILE": str(scratch / "production.env"),
            "OFC_HTTPS_PORT": str(port),
            "OFC_BIND_ADDRESS": args.bind_address,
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

        if args.snap_entrypoint_nnp:
            # Apply trial mounts last.
            base = base[:-2] + ["-f", str(ROOT / "compose.snap.yml"), "-f", str(override)]
        result["snap_entrypoint_nnp"] = args.snap_entrypoint_nnp
        result["backup_location"] = {
            "data_root": str(scratch),
            "backup_root": str(vault),
            "separate_filesystem": scratch.stat().st_dev != vault.stat().st_dev,
        }

        def compose(*cmd, check=True):
            if args.snap_entrypoint_nnp and len(cmd) >= 4 and cmd[:3] == ("exec", "-T", "api"):
                cmd = (*cmd[:3], "setpriv", "--no-new-privs", "--", *cmd[3:])
            if args.snap_entrypoint_nnp and len(cmd) >= 4 and cmd[:3] == ("exec", "-T", "ui"):
                cmd = (*cmd[:3], "/bin/busybox", "setpriv", "--no-new-privs", *cmd[3:])
            p = subprocess.run(base + list(cmd), env=env, capture_output=True, text=True)
            if check and p.returncode:
                raise RuntimeError("Compose " + str(cmd) + " failed: " + p.stderr[-3000:])
            return p.stdout

        setup = """import os
from pathlib import Path
for p in Path('/trial').iterdir():
 if p.name in ('data','database','sources','backups','key','backup-key'):os.chown(p,10001,10001)
for p in Path('/trial/sources').iterdir():os.chown(p,10001,10001)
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
                f"{vault}:/vault",
                args.api_image,
                "python",
                "-c",
                "import os;os.chown('/vault',10001,10001)",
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
 db.add(Project(id=3,name='Unrelated synthetic'))
 for i,name in enumerate(('admin','author','reviewer','outsider'),1):db.add(User(id=i,username=name,password_hash=hasher.hash('synthetic-password-'+name),admin=name=='admin'))
 db.commit()
 for i,role in ((2,'author'),(3,'reviewer')):db.add(Membership(user_id=i,project_id=2,role=role))
 db.add(Membership(user_id=4,project_id=3,role='author'))
 db.commit()
"""
            compose("run", "--rm", "-T", "--no-deps", "api", "python", "-c", seed)
            compose("up", "-d", "--wait", "--wait-timeout", "90", "stub", "api", "ui")
            from qualification_helpers import (
                inspect_security,
                probe_lan,
                recovery_inventory,
                seed_mixed_files,
                verify_restored,
            )

            result["effective_security"] = inspect_security(
                compose, require_nnp=not args.diagnostic_without_nnp
            )
            result["database_runtime"] = json.loads(
                compose(
                    "exec",
                    "-T",
                    "api",
                    "python",
                    "-c",
                    "import os,sqlite3,json;from app.db.session import get_engine;"
                    "c=get_engine().connect();print(json.dumps({'ofc_commit':os.environ.get('OFC_COMMIT'),"
                    "'sqlite':sqlite3.sqlite_version,'journal_mode':c.exec_driver_sql('PRAGMA journal_mode').scalar(),"
                    "'synchronous':c.exec_driver_sql('PRAGMA synchronous').scalar()}));c.close()",
                )
            )
            if args.lan_probe_host:
                result["lan_client"] = probe_lan(args.lan_probe_host, args.bind_address, port)
            jar = http.cookiejar.CookieJar()
            context = ssl.create_default_context(cafile=str(scratch / "tls/server.crt"))
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPCookieProcessor(jar),
                urllib.request.HTTPSHandler(context=context),
            )
            origin = f"https://{args.bind_address}:{port}"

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
                {
                    "name": "restore-fixture",
                    "dialect": "sqlite",
                    "dsn": source_root + "/restore.sqlite3",
                },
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
            mixed = seed_mixed_files(request) if args.extended_recovery else None
            result["mixed_uploads"] = mixed["inventory"] if mixed else None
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
            if mixed:
                for report in reports:
                    request(
                        f"/reports/{report['id']}/theme/import",
                        {"source": "file", "source_id": mixed["theme_id"], "version": 1},
                    )
            expected_version = 3 if mixed else 2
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
                assert report["version"] == expected_version and "42" in report["body_md"], report
                request(f"/reports/{r['id']}/review", {"version": report["version"]})
            login("reviewer")
            for r in reports:
                request(
                    f"/reports/{r['id']}/approve",
                    {
                        "version": expected_version,
                        "resolution": "Synthetic numeric source manually matched for fixture.",
                    },
                )
                for fmt in ("md", "html", "docx"):
                    blob = request(f"/reports/{r['id']}/export.{fmt}", raw=True)
                    assert blob
            login("author")
            for r in reports:
                request(f"/reports/{r['id']}/publish", {"version": expected_version})

            def read(_):
                start = time.monotonic()
                request("/reports")
                return time.monotonic() - start

            for label, workers, count in [
                ("steady", 2, 100),
                ("five_readers", 5, 100),
                ("burst", 20, 100),
            ]:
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
                result[label]["provisional_p95_target_met"] = sample[int(count * 0.95) - 1] < 2
                result[label]["one_second_p95_met"] = sample[int(count * 0.95) - 1] <= 1
            result["read_conditions"] = {
                "endpoint": "GET /api/reports",
                "requests_per_condition": 100,
                "order": ["steady:2", "five_readers:5", "burst:20"],
                "warmup": "No explicit warm-up; fixture setup and 100 steady reads precede five readers",
                "generation_active": False,
                "completed_synthetic_generations": 2,
                "sessions": 1,
                "instrumented": args.trace_latency,
            }
            if args.editor_latency:
                from editor_latency import measure_editors

                result["editor_latency"] = measure_editors(compose, origin, context)
            if args.latency_only:
                result["dataset"] = recovery_inventory(compose)
                result["status"] = "latency_diagnostic_completed"
                return
            ids = compose("ps", "-q").split()
            result["container_stats"] = subprocess.check_output(
                ["docker", "stats", "--no-stream", "--format", "{{json .}}", *ids], text=True
            ).splitlines()
            checkpoint = """import time,json,datetime
from sqlalchemy.orm import Session
from app.db.session import get_engine
from app.models import AuditEvent
with Session(get_engine()) as db:
 start=time.time()
 db.add(AuditEvent(actor=1,project_id=2,action='qualification.checkpoint',object_ref='synthetic-recovery',decision='allow',correlation_id='recovery-checkpoint',created_at=datetime.datetime.now(datetime.timezone.utc)))
 db.commit()
 end=time.time()
 print(json.dumps({'commit_started_epoch':start,'commit_completed_epoch':end}))
"""
            result["recovery_checkpoint"] = json.loads(
                compose("exec", "-T", "api", "python", "-c", checkpoint)
            )
            before = recovery_inventory(compose)
            result["dataset"] = before
            result["backup_started_epoch"] = time.time()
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
            result["newest_recovered_commit_epoch"] = before["newest_audit_epoch"]
            result["snapshot_commit_age_seconds"] = round(
                result["backup"]["rpo_snapshot_epoch"] - before["newest_audit_epoch"], 3
            )
            recovery_start = time.monotonic()
            if args.crash_restart:
                compose("kill", "-s", "SIGKILL", "api")
                compose("up", "-d", "api")
            else:
                compose("restart", "api")
            result["restart_kind"] = "SIGKILL" if args.crash_restart else "graceful"
            for _ in range(100):
                try:
                    if request("/ready")["status"] == "ready":
                        break
                except (OSError, urllib.error.URLError):
                    pass
                time.sleep(0.2)
            assert request(f"/reports/{reports[0]['id']}")["editorial_status"] == "published"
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
            ui_probe = subprocess.run(
                [
                    "docker",
                    "exec",
                    compose("ps", "-q", "ui").strip(),
                    "/bin/busybox",
                    "setpriv",
                    "--no-new-privs",
                    "wget",
                    "--spider",
                    "--timeout=3",
                    "--no-check-certificate",
                    "-q",
                    "https://1.1.1.1",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            result["ui_egress_probe"] = {
                "destination": "https://1.1.1.1",
                "exit": ui_probe.returncode,
                "reachable": ui_probe.returncode == 0,
                "credentials_sent": False,
            }
            # Restore authenticated data into a fresh filesystem, then mount it at /data.
            restore_started = time.monotonic()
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
                    runtime_root,
                )
            )
            compose("down")
            env["OFC_STORAGE"] = str(vault / "restored")
            env["OFC_DATABASE_STORAGE"] = str(vault / "restored/db")
            compose("--profile", "maintenance", "run", "--rm", "-T", "migrate")
            recovered_snapshot = recovery_inventory(compose, stopped=True)
            result["recovered_snapshot_newest_commit_epoch"] = recovered_snapshot[
                "newest_audit_epoch"
            ]
            result["snapshot_commit_age_seconds"] = round(
                result["backup"]["rpo_snapshot_epoch"] - recovered_snapshot["newest_audit_epoch"], 3
            )

            compose("up", "-d", "--wait", "--wait-timeout", "90", "stub", "api", "ui")
            result["restore_checks"] = verify_restored(compose, before)
            # Old browser sessions must be invalid after restoring.
            try:
                request("/reports")
                raise AssertionError("Restored browser session was not revoked")
            except urllib.error.HTTPError as error:
                assert error.code == 401
            try:
                login("outsider")
                raise AssertionError("Unrelated user gained project access")
            except urllib.error.HTTPError as error:
                assert error.code in (403, 404)
            try:
                request(f"/reports/{reports[0]['id']}")
                raise AssertionError("Unrelated user read a restored report")
            except urllib.error.HTTPError as error:
                assert error.code in (403, 404)
            result["restore_checks"]["unrelated_user_denied"] = True
            login("reviewer")
            for r in reports:
                restored = request(f"/reports/{r['id']}")
                assert (
                    restored["editorial_status"] == "published"
                    and restored["version"] == expected_version
                )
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

            result["recovered_commit_age_at_acceptance_seconds"] = round(
                time.time() - recovered_snapshot["newest_audit_epoch"], 3
            )
            if args.previous_api_image and args.previous_ui_image:
                rollback_started = time.monotonic()
                compose("down")
                compose(
                    "run",
                    "--rm",
                    "-T",
                    "--no-deps",
                    "api",
                    "python",
                    "-m",
                    "app.operations",
                    "restore",
                    "/backup/synthetic.ofcb",
                    "--key-file",
                    "/run/secrets/backup-key",
                    "--destination",
                    "/backup/rollback",
                    "--runtime-root",
                    runtime_root,
                )
                # Restore using this candidate's scalable reader. Before running
                # an older SQLite build, checkpoint and leave WAL on this copy only.
                compose(
                    "run",
                    "--rm",
                    "-T",
                    "--no-deps",
                    "api",
                    "python",
                    "-c",
                    "import sqlite3; c=sqlite3.connect('/backup/rollback/db/ofc.sqlite3');"
                    "assert c.execute('PRAGMA journal_mode=DELETE').fetchone()[0]=='delete';c.close()",
                )
                env["OFC_API_IMAGE"] = args.previous_api_image
                env["OFC_UI_IMAGE"] = args.previous_ui_image
                env["OFC_STORAGE"] = str(vault / "rollback")
                env["OFC_DATABASE_STORAGE"] = str(vault / "rollback/db")
                compose("--profile", "maintenance", "run", "--rm", "-T", "migrate")
                compose("up", "-d", "--wait", "--wait-timeout", "90", "stub", "api", "ui")
                checks = verify_restored(compose, before)
                login("reviewer")
                for r in reports:
                    assert b"42" in request(f"/reports/{r['id']}/export.md", raw=True)
                result["rollback"] = {
                    "api_image": args.previous_api_image,
                    "ui_image": args.previous_ui_image,
                    "kind": "previous unapproved candidate, not an established production release",
                    "restore_tool": args.api_image,
                    "journal_mode_before_previous_release": "delete",
                    "seconds": round(time.monotonic() - rollback_started, 3),
                    "checks": checks,
                }
            result["provisional_targets_met"] = (
                result["steady"]["provisional_p95_target_met"]
                and result["burst"]["provisional_p95_target_met"]
                and result["restart_seconds"] < 60
                and result["fresh_instance_restore_seconds"] < 60
            )
            result["status"] = (
                "passed"
                if result["provisional_targets_met"]
                else "functional_checks_passed_target_miss"
            )
        finally:
            if result["status"] == "failed":
                args.output.parent.mkdir(exist_ok=True, parents=True)
                args.output.with_suffix(".containers.log").write_text(
                    compose("logs", "--no-color", "--tail", "100", check=False)
                )
            result["invocation"] = __import__("sys").argv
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
                    f"{vault}:/vault",
                    args.api_image,
                    "python",
                    "-c",
                    f"import os\nfor root,dirs,files in os.walk('/vault'):\n os.chown(root,{os.getuid()},{os.getgid()})\n for name in files:os.chown(os.path.join(root,name),{os.getuid()},{os.getgid()})",
                ],
                capture_output=True,
            )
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
