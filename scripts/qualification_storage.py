"""Read-only counters for exactly one qualification container; no command lines/environment."""

import argparse
import json
import subprocess
import time
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("container")
p.add_argument("output", type=Path)
a = p.parse_args()
with a.output.open("x") as out:
    while True:
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Pid}}", a.container],
            capture_output=True,
            text=True,
        )
        if result.returncode or not result.stdout.strip().isdecimal() or int(result.stdout) == 0:
            break
        pid = int(result.stdout)
        try:
            group = next(
                r.split(":", 2)[2]
                for r in Path(f"/proc/{pid}/cgroup").read_text().splitlines()
                if r.startswith("0::")
            )
            root = Path("/sys/fs/cgroup") / group.lstrip("/")
            row = {"epoch": time.time(), "pid": pid}
            for name in [
                "cpu.stat",
                "cpu.pressure",
                "io.stat",
                "io.pressure",
                "memory.events",
                "memory.pressure",
                "memory.current",
            ]:
                row[name] = (root / name).read_text()
            row["host_diskstats"] = [
                r
                for r in Path("/proc/diskstats").read_text().splitlines()
                if r.split()[2] in ("sda", "sdb", "nvme2n1")
            ]
            out.write(json.dumps(row) + "\n")
            out.flush()
        except (OSError, StopIteration):
            break
        time.sleep(2)
