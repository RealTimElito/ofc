import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts/cleanup_holders.py"


def test_cleanup_output_allowlist_excludes_synthetic_credentials(tmp_path):
    secret = "SYNTHETIC_" + os.urandom(24).hex()
    proc = tmp_path / "proc"
    p = proc / "123"
    (p / "ns").mkdir(parents=True)
    (p / "ns/mnt").symlink_to("mnt:[456]")
    for name in ("cmdline", "environ", "comm"):
        (p / name).write_text(secret)
    (p / "mountinfo").write_text(
        f"10 9 252:0 / /qualification ro,secret={secret} - ext4 {secret} rw\n"
        f"{secret} 9 252:0 / /qualification rw - ext4 source rw\n"
    )
    r = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--proc-root",
            str(proc),
            "--major",
            "252",
            "--minor",
            "0",
            "--mountpoint",
            "/qualification",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert secret not in r.stdout + r.stderr
    assert not r.stderr
    assert json.loads(r.stdout) == {
        "device_major": 252,
        "device_minor": 0,
        "holders": [
            {
                "pid": 123,
                "mount_namespace": 456,
                "mount_id": 10,
                "parent_mount_id": 9,
                "read_only": True,
            }
        ],
    }
    # The diagnostic must not depend on these fields even being readable.
    for name in ("cmdline", "environ", "comm"):
        (p / name).unlink()
        (p / name).mkdir()
    repeat = subprocess.run(r.args, capture_output=True, text=True, check=True)
    assert repeat.stdout == r.stdout and not repeat.stderr

    # Device-wide cleanup must also identify a bind mount at another path without emitting it.
    with (p / "mountinfo").open("a") as out:
        out.write(f"11 9 252:0 / /bind-{secret} rw - ext4 {secret} rw\n")
    aliases = subprocess.run(r.args[:-2], capture_output=True, text=True, check=True)
    assert secret not in aliases.stdout + aliases.stderr
    holders = json.loads(aliases.stdout)["holders"]
    assert [h["mount_id"] for h in holders] == [10, 11]
    assert all(
        set(h) == {"pid", "mount_namespace", "mount_id", "parent_mount_id", "read_only"}
        for h in holders
    )


def test_cleanup_errors_do_not_echo_secret_path(tmp_path):
    secret = "SYNTHETIC_" + os.urandom(24).hex()
    r = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--proc-root",
            str(tmp_path / secret),
            "--major",
            "252",
            "--minor",
            "0",
            "--mountpoint",
            "/qualification",
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 1
    assert secret not in r.stdout + r.stderr
    assert r.stderr == "Process metadata unavailable\n"


def test_invalid_arguments_never_echo_values():
    secret = "SYNTHETIC_" + os.urandom(24).hex()
    for args in [["--major", secret], ["--unexpected", secret]]:
        r = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
        assert r.returncode == 2
        assert secret not in r.stdout + r.stderr
        assert r.stderr == "Invalid diagnostic arguments\n"
