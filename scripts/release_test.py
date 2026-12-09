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
    args = p.parse_args()
    out = ROOT / "evidence"
    out.mkdir(exist_ok=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "backend"),
        "OFC_PYTHON": sys.executable,
        "OFC_TEST_CONNECTORS": "1" if args.full else "0",
    }
    commands = [
        ([sys.executable, "-m", "ruff", "check", "backend", "scripts", "tests"], ROOT),
        ([sys.executable, "-m", "pytest", "-q", "--junitxml=evidence/pytest.xml"], ROOT),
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
            (["docker", "build", "-f", "docker/Dockerfile.ui", "-t", f"ofc-ui:{sha}", "."], ROOT),
            (
                [
                    sys.executable,
                    "scripts/deployment_trial.py",
                    "--api-image",
                    f"ofc-api:{sha}",
                    "--ui-image",
                    f"ofc-ui:{sha}",
                    "--output",
                    "evidence/deployment.json",
                ],
                ROOT,
            ),
        ]
    if args.full and args.diagnostic_without_nnp:
        commands[-1][0].append("--diagnostic-without-nnp")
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
                    "production_security_profile": not args.diagnostic_without_nnp,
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
