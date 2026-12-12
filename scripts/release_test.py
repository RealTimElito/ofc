"""One entry point; all data is disposable and all model responses are synthetic."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--full",
        action="store_true",
        help="Include disposable real DBs and production Compose trial",
    )
    p.add_argument(
        "--scan",
        action="store_true",
        help="Connected dependency audit; image audit is in build-bundle",
    )
    p.add_argument(
        "--diagnostic-without-nnp",
        action="store_true",
        help="Label the Compose trial diagnostic; production security is not qualified",
    )
    p.add_argument(
        "--snap-entrypoint-nnp",
        action="store_true",
        help="Test the Spock per-process NNP workaround",
    )
    p.add_argument("--output-dir", type=Path, default=ROOT / "evidence")
    p.add_argument(
        "--reuse-ui-image", help="Exact preserved UI sha256 image ID; no UI source changes allowed"
    )
    p.add_argument("--ui-source-commit")
    args = p.parse_args()
    if args.snap_entrypoint_nnp and args.diagnostic_without_nnp:
        p.error("Cannot combine effective NNP with the diagnostic override")
    out = args.output_dir.resolve()
    out.mkdir(exist_ok=True, parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    if args.reuse_ui_image:
        if not args.ui_source_commit or not args.reuse_ui_image.startswith("sha256:"):
            p.error("Preserved UI requires an exact image ID and --ui-source-commit")
        actual = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", args.reuse_ui_image], text=True
        ).strip()
        if actual != args.reuse_ui_image:
            p.error("UI image identity mismatch")
        subprocess.run(
            [
                "git",
                "diff",
                "--exit-code",
                args.ui_source_commit,
                sha,
                "--",
                "frontend",
                "docker/Dockerfile.ui",
                "docker/nginx-main.conf",
                "docker/nginx.conf",
                "docker/nginx.production.conf",
            ],
            cwd=ROOT,
            check=True,
        )
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "backend"),
        "OFC_PYTHON": sys.executable,
        "OFC_EVIDENCE_DIR": str(out),
        "OFC_PLAYWRIGHT_REPORT": str(out / "playwright.json"),
        "OFC_TEST_CONNECTORS": "1" if args.full else "0",
    }
    commands = [
        ([sys.executable, "-m", "ruff", "check", "backend", "scripts", "tests"], ROOT),
        ([sys.executable, "-m", "pytest", "-q", f"--junitxml={out / 'pytest.xml'}"], ROOT),
        (["npm", "ci"], ROOT / "frontend"),
        (["npm", "run", "build"], ROOT / "frontend"),
        (["npm", "test"], ROOT / "frontend"),
        (["npx", "playwright", "test"], ROOT / "frontend"),
    ]
    if args.scan:
        commands += [
            (
                [
                    sys.executable,
                    "-m",
                    "pip_audit",
                    "--local",
                    "--format",
                    "json",
                    "--output",
                    str(out / "python-audit-after.json"),
                ],
                ROOT,
            ),
            (["npm", "audit", "--audit-level=low"], ROOT / "frontend"),
        ]
    if args.full:
        commands += [
            (
                [
                    "docker",
                    "build",
                    "--build-arg",
                    f"OFC_COMMIT={sha}",
                    "-f",
                    "docker/Dockerfile.api",
                    "-t",
                    f"ofc-api:{sha}",
                    ".",
                ],
                ROOT,
            ),
            (
                (
                    ["docker", "tag", args.reuse_ui_image, f"ofc-ui:{sha}"]
                    if args.reuse_ui_image
                    else [
                        "docker",
                        "build",
                        "-f",
                        "docker/Dockerfile.ui",
                        "-t",
                        f"ofc-ui:{sha}",
                        ".",
                    ]
                ),
                ROOT,
            ),
            (
                [
                    sys.executable,
                    "scripts/deployment_trial.py",
                    "--api-image",
                    f"ofc-api:{sha}",
                    "--ui-image",
                    f"ofc-ui:{sha}",
                    "--output",
                    str(out / "deployment.json"),
                ],
                ROOT,
            ),
        ]
    if args.full and args.diagnostic_without_nnp:
        commands[-1][0].append("--diagnostic-without-nnp")
    if args.full and args.snap_entrypoint_nnp:
        commands[-1][0].append("--snap-entrypoint-nnp")
    results = []
    for i, (command, cwd) in enumerate(commands):
        start = time.monotonic()
        print("Running:", " ".join(command), flush=True)
        log = out / f"release-test-{i:02}.log"
        with log.open("w") as stream:
            run = subprocess.run(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
        results.append(
            {
                "command": command,
                "cwd": str(cwd.relative_to(ROOT)),
                "exit_code": run.returncode,
                "seconds": round(time.monotonic() - start, 3),
                "log": log.name,
            }
        )
        (out / "release-tests.json").write_text(
            json.dumps(
                {
                    "commit": sha,
                    "synthetic_model": True,
                    "full": args.full,
                    "production_security_profile": not (
                        args.diagnostic_without_nnp or args.snap_entrypoint_nnp
                    ),
                    "snap_entrypoint_nnp": args.snap_entrypoint_nnp,
                    "preserved_ui_image": args.reuse_ui_image,
                    "ui_source_commit": args.ui_source_commit,
                    "results": results,
                },
                indent=2,
            )
            + "\n"
        )
        if run.returncode:
            print(log.read_text()[-6000:])
            raise SystemExit(run.returncode)
    print("Requested checks passed. Real Qwen qualification and owner approval are separate gates.")


if __name__ == "__main__":
    main()
