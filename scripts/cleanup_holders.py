"""Read-only mount-holder diagnostic. Never read or emit process arguments or environment."""

import argparse
import json
import os
import re
from pathlib import Path


def inspect_holders(proc, major, minor, target):
    device = f"{major}:{minor}"
    result = []
    for process in sorted(proc.iterdir(), key=lambda p: p.name):
        if not process.name.isdecimal():
            continue
        try:
            namespace = re.fullmatch(r"mnt:\[(\d+)\]", os.readlink(process / "ns/mnt"))
            if not namespace:
                continue
            for line in (process / "mountinfo").read_text().splitlines():
                fields = line.split()
                if (
                    len(fields) < 7
                    or fields[2] != device
                    or (target is not None and fields[4] != target)
                ):
                    continue
                if not fields[0].isdecimal() or not fields[1].isdecimal():
                    continue
                result.append(
                    {
                        "pid": int(process.name),
                        "mount_namespace": int(namespace[1]),
                        "mount_id": int(fields[0]),
                        "parent_mount_id": int(fields[1]),
                        "read_only": "ro" in fields[5].split(","),
                    }
                )
        except (OSError, UnicodeError):
            # Races/permissions are expected. Never print raw input or exception text.
            continue
    return {"device_major": major, "device_minor": minor, "holders": result}


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid diagnostic arguments\n")


def main():
    parser = SafeParser(description=__doc__)
    parser.add_argument("--major", type=int, required=True)
    parser.add_argument("--minor", type=int, required=True)
    parser.add_argument(
        "--mountpoint", help="Optional exact mountpoint filter; omit to include bind aliases"
    )
    parser.add_argument("--proc-root", type=Path, default=Path("/proc"))
    args = parser.parse_args()
    if args.major < 0 or args.minor < 0:
        parser.exit(2, "Device numbers must be nonnegative\n")
    try:
        result = inspect_holders(args.proc_root, args.major, args.minor, args.mountpoint)
    except OSError:
        parser.exit(1, "Process metadata unavailable\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
