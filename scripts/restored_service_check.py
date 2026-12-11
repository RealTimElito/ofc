"""Start fresh API/UI containers with only restored storage and verify an author read."""

import hashlib
import http.cookiejar
import json
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify_service(api_image, ui_image, host_root, runtime_root, expected_body_sha256):
    def run(*args):
        return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()

    token = "ofc-restored-" + secrets.token_hex(4)
    api, ui = token + "-api", token + "-ui"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"https://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="restored-tls-", dir=ROOT / "release") as temporary:
        tls = Path(temporary)
        run(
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
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(tls / "server.key"),
            "-out",
            str(tls / "server.crt"),
        )
        # Disposable TLS key, reachable only inside this private host directory
        # and the UI's read-only bind mount; not a production credential.
        (tls / "server.key").chmod(0o644)
        tls.chmod(0o755)
        run("docker", "network", "create", "--internal", token)
        try:
            run(
                "docker",
                "run",
                "-d",
                "--name",
                api,
                "--network",
                token,
                "--network-alias",
                "api",
                "--user",
                "10001:10001",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--memory",
                "1g",
                "--memory-swap",
                "1g",
                "--cpus",
                "2",
                "--pids-limit",
                "128",
                "--tmpfs",
                "/tmp:rw,nosuid,size=256m",
                "--env",
                f"OFC_DATA_DIR={runtime_root}",
                "--env",
                "OFC_COOKIE_SECURE=true",
                "--env",
                "OFC_SECRET_KEY=synthetic-backup-qualification-only",
                "--env",
                f"OFC_CORS_ORIGINS={origin}",
                "--env",
                "LLM_BASE_URL=http://127.0.0.1:9/v1",
                "--env",
                "OFC_ALLOWED_LLM_URLS=http://127.0.0.1:9/v1",
                "--mount",
                f"type=bind,src={host_root},dst={runtime_root}",
                "--entrypoint",
                "setpriv",
                api_image,
                "--no-new-privs",
                "--",
                "uvicorn",
                "app.main:app",
                "--host",
                "0.0.0.0",
                "--port",
                "8000",
                "--no-access-log",
            )
            run(
                "docker",
                "run",
                "-d",
                "--name",
                ui,
                "--network",
                token,
                "--publish",
                f"127.0.0.1:{port}:8443",
                "--user",
                "101:101",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--memory",
                "128m",
                "--cpus",
                "0.5",
                "--pids-limit",
                "64",
                "--tmpfs",
                "/tmp:rw,nosuid,size=32m",
                "--mount",
                f"type=bind,src={tls},dst=/tls,readonly",
                "--mount",
                f"type=bind,src={ROOT}/docker/nginx.production.conf,dst=/etc/nginx/conf.d/default.conf,readonly",
                "--entrypoint",
                "/bin/busybox",
                ui_image,
                "setpriv",
                "--no-new-privs",
                "/docker-entrypoint.sh",
                "nginx",
                "-g",
                "daemon off;",
            )
            run("docker", "network", "connect", "bridge", ui)
            context = ssl.create_default_context(cafile=str(tls / "server.crt"))
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPSHandler(context=context),
                urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            )
            for _ in range(120):
                try:
                    opener.open(origin + "/api/health", timeout=1).close()
                    break
                except OSError:
                    time.sleep(0.5)
            else:
                raise RuntimeError("Restored HTTPS service did not start")
            with opener.open(origin, timeout=30) as response:
                html = response.read().decode()
            assert "<html" in html and "<script" in html
            request = urllib.request.Request(
                origin + "/api/auth/login",
                json.dumps(
                    {"username": "editor0", "password": "synthetic-editor-password"}
                ).encode(),
                {"Content-Type": "application/json", "Origin": origin},
            )
            opener.open(request, timeout=30).close()
            with opener.open(origin + "/api/reports/1", timeout=30) as response:
                report = json.loads(response.read())
            actual = hashlib.sha256(report["body_md"].encode()).hexdigest()
            assert actual == expected_body_sha256
            return {
                "https_origin": origin,
                "certificate_verified": True,
                "ui_html_available": True,
                "author_login": True,
                "report_id": report["id"],
                "revision_id": report["current_revision_id"],
                "body_sha256": actual,
                "verified_epoch": time.time(),
                "api_image_id": run("docker", "image", "inspect", "--format", "{{.Id}}", api_image),
                "ui_image_id": run("docker", "image", "inspect", "--format", "{{.Id}}", ui_image),
                "original_storage_mounted": False,
                "host_scope": "fresh containers on Spock, same-host rehearsal",
            }
        finally:
            subprocess.run(["docker", "rm", "-f", ui, api], capture_output=True)
            subprocess.run(["docker", "network", "rm", token], capture_output=True)
