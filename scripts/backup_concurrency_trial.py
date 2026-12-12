"""Five HTTP editors versus encrypted backups on a retained disposable fixture.

Run the seed worker once first. Each run resets only that fixture's database
from its seed, starts an isolated loopback API, records failures without retries
of ambiguous saves, and restores every completed backup. Never calls a model.
"""

import argparse
import concurrent.futures
import http.cookiejar
import json
import math
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def shell(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def stats(rows):
    if not rows:
        return {"count": 0}
    values = sorted(r["milliseconds"] for r in rows)
    return {
        "count": len(rows),
        "p95_ms": values[math.ceil(len(values) * 0.95) - 1],
        "max_ms": values[-1],
        "errors": sum(r["status"] != 200 for r in rows),
        "statuses": {
            str(s): sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})
        },
    }


class Editor:
    def __init__(self, origin, index):
        self.origin = origin
        self.index = index
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar)
        )

    def request(self, path, body=None, method=None):
        headers = {"Content-Type": "application/json", "Origin": self.origin}
        csrf = next((x.value for x in self.jar if x.name == "ofc_csrf"), None)
        if csrf:
            headers["X-CSRF-Token"] = csrf
        request = urllib.request.Request(
            self.origin + "/api" + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
            method=method,
        )
        start = time.time()
        tick = time.monotonic()
        try:
            with self.opener.open(request, timeout=90) as response:
                data = json.loads(response.read())
                status = response.status
                correlation = response.headers.get("X-Request-ID")
        except urllib.error.HTTPError as error:
            status, data, correlation = error.code, {}, error.headers.get("X-Request-ID")
            error.close()
        except (OSError, TimeoutError) as error:
            status, data, correlation = 0, {"error": type(error).__name__}, None
        return data, dict(
            start_epoch=start,
            end_epoch=time.time(),
            milliseconds=(time.monotonic() - tick) * 1000,
            status=status,
            correlation_id=correlation,
            editor=self.index,
        )

    def login(self):
        _, response = self.request(
            "/auth/login",
            {"username": f"editor{self.index}", "password": "synthetic-editor-password"},
        )
        assert response["status"] == 200, response


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument(
        "--ui-image", help="Also start fresh HTTPS API/UI with only restored storage"
    )
    parser.add_argument("--label", required=True)
    parser.add_argument("--cycles", type=int, default=1)
    parser.add_argument("--repository", action="store_true", help="Test immutable recovery points")
    parser.add_argument(
        "--separate-backup", action="store_true", help="Run bulk I/O in its own bounded container"
    )
    parser.add_argument(
        "--cycle-interval", type=float, default=0, help="Minimum seconds between snapshots"
    )
    parser.add_argument(
        "--interrupt-cycle", type=int, help="Kill an extra backup before this zero-based cycle"
    )
    parser.add_argument("--database-dir", type=Path, help="Isolated fast volume bound at /data/db")
    parser.add_argument("--profile", action="store_true", help="Mount timing-only diagnostic shim")
    parser.add_argument("--restore-root", type=Path, help="Separate prepared restore filesystem")
    parser.add_argument("--max-gib", type=int, default=24)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert args.cycles > 0
    name = "ofc-boundary-" + args.label
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    mounts = [
        "--mount",
        f"type=bind,src={args.fixture}/live,dst=/data",
        "--mount",
        f"type=bind,src={args.fixture}/control,dst=/trial",
        "--mount",
        f"type=bind,src={args.vault},dst=/backup",
        "--mount",
        f"type=bind,src={ROOT}/scripts/backup_boundary_worker.py,dst=/worker.py,readonly",
    ]
    if args.repository:
        mounts += [
            "--mount",
            f"type=bind,src={ROOT}/scripts/repository_boundary_worker.py,dst=/repository-worker.py,readonly",
        ]
    if args.database_dir:
        mounts += ["--mount", f"type=bind,src={args.database_dir},dst=/data/db"]
    if args.profile:
        mounts += [
            "--mount",
            f"type=bind,src={ROOT}/scripts/qualification_profile.py,dst=/app/qualification_profile.py,readonly",
        ]
    if args.restore_root:
        mounts += ["--mount", f"type=bind,src={args.restore_root},dst=/restore"]
    common = [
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
        "OFC_COOKIE_SECURE=false",
        "--env",
        "OFC_SECRET_KEY=synthetic-backup-qualification-only",
        "--env",
        f"OFC_CORS_ORIGINS={origin}",
        "--env",
        "LLM_BASE_URL=http://127.0.0.1:9/v1",
        "--env",
        "OFC_ALLOWED_LLM_URLS=http://127.0.0.1:9/v1",
        *mounts,
        "--entrypoint",
        "setpriv",
    ]
    shell(
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        *common,
        args.image,
        "--no-new-privs",
        "--",
        "python",
        "-c",
        "from pathlib import Path; import shutil; "
        "[p.unlink(missing_ok=True) for p in Path('/data/db').glob('ofc.sqlite3*')]; "
        "shutil.copyfile('/trial/seed.sqlite3','/data/db/ofc.sqlite3'); "
        "Path('/data/db/ofc.sqlite3').chmod(0o600)",
    )
    shell(
        "docker",
        "run",
        "-d",
        "--name",
        name,
        "--publish",
        f"127.0.0.1:{port}:8000",
        *common,
        args.image,
        "--no-new-privs",
        "--",
        "uvicorn",
        "qualification_profile:app" if args.profile else "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        "8000",
        "--no-access-log",
        "--limit-concurrency",
        "32",
    )

    def execute(*arguments, **kwargs):
        return shell(
            "docker", "exec", name, "setpriv", "--no-new-privs", "--", *arguments, **kwargs
        )

    worker_runs = []

    def backup_execute(*arguments):
        if not args.separate_backup:
            return execute(*arguments)
        worker_name = name + "-backup"
        worker_runs.append(
            {
                "started_epoch": time.time(),
                "container": worker_name,
                "memory_bytes": 1024**3,
                "cpus": 2,
            }
        )
        try:
            return shell(
                "docker",
                "run",
                "--rm",
                "--name",
                worker_name,
                "--network",
                "none",
                *common,
                args.image,
                "--no-new-privs",
                "--",
                *arguments,
            )
        finally:
            worker_runs[-1]["finished_epoch"] = time.time()

    stop = threading.Event()
    monitor_stop = threading.Event()
    monitor = None
    rows = []
    peaks = {}
    footprint_samples = []
    result = dict(
        status="failed",
        label=args.label,
        image=args.image,
        image_id=shell("docker", "image", "inspect", "--format", "{{.Id}}", args.image),
        workload="5 independent HTTP sessions; PATCH own 1200-word report then 1s think time; GET only after errors",
        generation_active=False,
        warmup_saves_per_editor=2,
        transport="loopback HTTP diagnostic",
        security_profile="process NNP diagnostic; production container NNP gate remains open",
        cycles=[],
        repository_mode=args.repository,
        separate_backup_container=args.separate_backup,
        backup_worker_runs=worker_runs,
        cycle_interval_seconds=args.cycle_interval,
        fixture=json.loads(execute("cat", "/trial/fixture.json")),
    )
    try:
        for _ in range(90):
            try:
                if urllib.request.urlopen(origin + "/api/health", timeout=1).status == 200:
                    break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError("API did not start")
        editors = [Editor(origin, i) for i in range(5)]
        body = "SYNTHETIC widgets report text. " * 300
        for editor in editors:
            editor.login()
            report, response = editor.request(
                "/reports",
                {"title": f"Editor {editor.index}", "use_all_examples": False, "file_ids": [1]},
            )
            assert response["status"] == 200, response
            for _ in range(2):
                report, response = editor.request(
                    f"/reports/{report['id']}",
                    {"version": report["version"], "body_md": body},
                    "PATCH",
                )
                assert response["status"] == 200, response
            editor.report = report

        def editing(editor):
            count = 0
            while not stop.is_set():
                count += 1
                marker = f"BOUNDARY:{args.label}:{editor.index}:{count}:{time.time_ns()}"
                report, row = editor.request(
                    f"/reports/{editor.report['id']}",
                    {"version": editor.report["version"], "body_md": body + "\n" + marker},
                    "PATCH",
                )
                row.update(
                    kind="save",
                    marker=marker,
                    report_id=editor.report["id"],
                    revision_id=report.get("current_revision_id"),
                )
                rows.append(row)
                if row["status"] == 200:
                    editor.report = report
                else:
                    # A failed acknowledgement may still have committed a revision.
                    # Refresh, record that request separately, never blindly retry.
                    report, opening = editor.request(f"/reports/{editor.report['id']}")
                    rows.append(opening | {"kind": "resync_open"})
                    if opening["status"] == 200:
                        editor.report = report
                stop.wait(1)

        def sample_disk():
            while not monitor_stop.is_set():
                try:
                    paths = ["/data", "/backup", "/trial"] + (
                        ["/restore"] if args.restore_root else []
                    )
                    usage = execute("du", "-s", "--block-size=1", *paths)
                    sample = {line.split()[1]: int(line.split()[0]) for line in usage.splitlines()}
                    footprint_samples.append({"epoch": time.time(), **sample})
                    for path, size in sample.items():
                        peaks[path] = max(peaks.get(path, 0), size)
                except subprocess.CalledProcessError:
                    pass
                monitor_stop.wait(2)

        monitor = threading.Thread(target=sample_disk, daemon=True)
        monitor.start()
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(editing, e) for e in editors]
            try:
                time.sleep(10)
                for cycle in range(args.cycles):
                    archive = f"/backup/{args.label}-{cycle}.ofcb"
                    events = f"/trial/{args.label}-{cycle}.events.jsonl"
                    if cycle and args.cycle_interval:
                        prior_start = result["cycles"][-1]["backup"]["rpo_snapshot_epoch"]
                        time.sleep(max(0, prior_start + args.cycle_interval - time.time()))
                    if args.repository and cycle == args.interrupt_cycle:
                        result["interruption"] = json.loads(
                            backup_execute(
                                "python", "/repository-worker.py", "interrupt", "/backup/repository"
                            )
                        )
                    start = time.time()
                    if args.repository:
                        backup = json.loads(
                            backup_execute(
                                "python", "/repository-worker.py", "backup", "/backup/repository"
                            )
                        )
                        backup["rpo_snapshot_epoch"] = backup["snapshot_epoch"]
                        completed = backup["independently_restorable_epoch"]
                        trace = []
                        for capture in backup.get("capture_passes", [backup]):
                            trace.extend(
                                [
                                    {
                                        "event": "writer_lock_acquired",
                                        "epoch": capture["snapshot_epoch"],
                                    },
                                    {
                                        "event": "writer_lock_released",
                                        "epoch": capture["snapshot_epoch"]
                                        + capture["writer_lock_seconds"],
                                    },
                                ]
                            )
                    else:
                        backup = json.loads(
                            backup_execute("python", "/worker.py", "backup", archive, events)
                        )
                        completed = time.time()
                        trace = [json.loads(line) for line in execute("cat", events).splitlines()]
                    result["cycles"].append(
                        dict(
                            backup=backup,
                            events=trace,
                            started_epoch=start,
                            completed_epoch=completed,
                            archive=archive,
                        )
                    )
                    args.output.write_text(
                        json.dumps(result | {"save_samples_so_far": len(rows)}, indent=2)
                    )
                    print(
                        json.dumps({"cycle": cycle, "backup": backup, "save_samples": len(rows)}),
                        flush=True,
                    )
                    # Back-to-back cycles test the worst recoverable point as the
                    # next complete backup replaces the previous available point.
                time.sleep(10)
            finally:
                stop.set()
                for future in futures:
                    future.result()

        ledger = sorted(rows, key=lambda x: x["start_epoch"])
        ledger_path = args.output.with_suffix(".edits.json")
        ledger_path.write_text(json.dumps(ledger, indent=2))
        shell("docker", "cp", str(ledger_path), name + ":/trial/ledger.json")
        if args.profile:
            args.output.with_suffix(".profile.jsonl").write_text(
                execute("cat", "/tmp/ofc-profile.jsonl")
            )
        restart = time.monotonic()
        shell("docker", "kill", "--signal", "KILL", name)
        shell("docker", "start", name)
        for _ in range(60):
            try:
                if urllib.request.urlopen(origin + "/api/health", timeout=1).status == 200:
                    break
            except OSError:
                time.sleep(0.25)
        else:
            raise RuntimeError("Restart failed")
        result["kill_restart_seconds"] = time.monotonic() - restart
        result["live_verification"] = json.loads(
            execute("python", "/worker.py", "verify", "/data", "/trial/ledger.json")
        )
        result["saves"] = stats([r for r in rows if r["kind"] == "save"])
        gaps = []
        for editor in range(5):
            ends = sorted(
                r["end_epoch"]
                for r in rows
                if r["kind"] == "save" and r["editor"] == editor and r["status"] == 200
            )
            gaps.extend(b - a for a, b in zip(ends, ends[1:]))
        result["longest_gap_between_editor_acknowledgements_seconds"] = max(gaps, default=0)
        for cycle in result["cycles"]:
            samples = [
                r
                for r in rows
                if r["kind"] == "save"
                and r["start_epoch"] < cycle["completed_epoch"]
                and r["end_epoch"] > cycle["started_epoch"]
            ]
            cycle["saves_during_backup"] = stats(samples)
            cycle["successful_saves_during_backup"] = stats(
                [r for r in samples if r["status"] == 200]
            )
            released = next(
                e["epoch"] for e in cycle["events"] if e["event"] == "writer_lock_released"
            )
            intervals = [
                (cycle["events"][i]["epoch"], cycle["events"][i + 1]["epoch"])
                for i in range(len(cycle["events"]) - 1)
                if cycle["events"][i]["event"] == "writer_lock_acquired"
                and cycle["events"][i + 1]["event"] == "writer_lock_released"
            ]
            cycle["writer_lock_intervals"] = intervals
            cycle["writer_lock_seconds"] = sum(end - start for start, end in intervals)
            cycle["acknowledged_saves_while_writer_locked"] = sum(
                r["status"] == 200
                and any(
                    start <= r["start_epoch"] and r["end_epoch"] <= end for start, end in intervals
                )
                for r in samples
            )
            cycle["acknowledged_saves_after_unlock_before_backup_complete"] = sum(
                r["status"] == 200
                and released <= r["start_epoch"]
                and r["end_epoch"] <= cycle["completed_epoch"]
                for r in samples
            )
        args.output.write_text(json.dumps(result, indent=2))
        for index, cycle in enumerate(result["cycles"]):
            parent = "/restore" if args.restore_root else "/backup"
            destination = f"{parent}/{args.label}-restored-{index}"
            began = time.time()
            cycle["restore_started_epoch"] = began
            restore_command = [
                "python",
                "-m",
                "app.backup_repository" if args.repository else "app.operations",
                "restore",
                "/backup/repository" if args.repository else cycle["archive"],
                "--key-file",
                "/trial/key",
                "--destination",
                destination,
                "--max-bytes",
                str(args.max_gib * 1024**3),
            ]
            if args.repository:
                restore_command += ["--point", cycle["backup"]["point"]]
            cycle["restore"] = json.loads(execute(*restore_command))
            cycle["recovery_verification"] = json.loads(
                execute(
                    "python",
                    "/worker.py",
                    "verify",
                    destination,
                    "/trial/ledger.json",
                    str(cycle["backup"]["rpo_snapshot_epoch"]),
                )
            )
            cycle["restored_user_open"] = json.loads(
                execute("python", "/worker.py", "open", destination)
            )
            if args.ui_image:
                from restored_service_check import verify_service

                host_destination = (args.restore_root or args.vault) / Path(destination).name
                cycle["restored_https_service"] = verify_service(
                    args.image,
                    args.ui_image,
                    host_destination,
                    destination,
                    cycle["restored_user_open"]["body_sha256"],
                )
            verified = cycle.get("restored_https_service", cycle["restored_user_open"])[
                "verified_epoch"
            ]
            cycle["restore_through_user_open_seconds"] = verified - began
            cycle["restore_verified_epoch"] = verified
            newest = cycle["recovery_verification"]["newest_recovered_ack"]
            cycle["rpo_at_completion_upper_bound_seconds"] = (
                cycle["completed_epoch"] - newest["start_epoch"]
            )
            cycle["rpo_at_completion_lower_bound_seconds"] = (
                cycle["completed_epoch"] - newest["end_epoch"]
            )
            latest = cycle["recovery_verification"]["newest_recoverable_commit"]
            cycle["newest_recovered_commit_age_at_user_open_seconds"] = (
                verified - latest["request"]["start_epoch"]
            )
            cycle["committed_data_loss_upper_bound_seconds"] = (
                max(r["end_epoch"] for r in rows if r["kind"] == "save" and r["status"] == 200)
                - latest["request"]["start_epoch"]
            )
            if index:
                prior = result["cycles"][index - 1]["recovery_verification"]["newest_recovered_ack"]
                cycle["worst_cycle_rpo_upper_bound_seconds"] = (
                    cycle["completed_epoch"] - prior["start_epoch"]
                )
                cycle["worst_cycle_rpo_within_15_minutes"] = (
                    cycle["worst_cycle_rpo_upper_bound_seconds"] <= 900
                )
            args.output.write_text(json.dumps(result, indent=2))
            print(
                json.dumps(
                    {"restored": index, "rpo_upper": cycle["rpo_at_completion_upper_bound_seconds"]}
                ),
                flush=True,
            )
            # Keep encrypted archives, remove only this verified disposable restore.
            execute("python", "-c", "import shutil,sys; shutil.rmtree(sys.argv[1])", destination)
        result.update(
            status="passed",
            peak_allocated_bytes=peaks,
            disk_samples=footprint_samples,
            limitation="Same-host software/concurrency trial on Spock; no replacement-host RTO or real-model performance claim",
        )
    finally:
        stop.set()
        monitor_stop.set()
        if monitor:
            monitor.join(timeout=10)
        result["peak_allocated_bytes"] = peaks
        result["disk_samples"] = footprint_samples
        result["finished_epoch"] = time.time()
        args.output.write_text(json.dumps(result, indent=2))
        log = subprocess.run(
            ["docker", "logs", "--tail", "250", name], capture_output=True, text=True
        )
        args.output.with_suffix(".container.log").write_text(log.stdout + log.stderr)
        shell("docker", "rm", "-f", name)


if __name__ == "__main__":
    main()
