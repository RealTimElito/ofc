"""Summarize numeric disposable timing traces; no payloads or credentials."""

import argparse
import collections
import json
import math
from pathlib import Path


def distribution(values):
    ordered = sorted(values)
    if not ordered:
        return {"count": 0}
    return {
        "count": len(ordered),
        "p50_ms": ordered[math.ceil(len(ordered) * 0.5) - 1],
        "p95_ms": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "max_ms": ordered[-1],
    }


def analyze(path):
    trial = json.loads(path.read_text())
    ledger = json.loads(path.with_suffix(".edits.json").read_text())
    trace = [json.loads(x) for x in path.with_suffix(".profile.jsonl").read_text().splitlines()]
    by_trace = collections.defaultdict(list)
    responses, audit_members = {}, {}
    for row in trace:
        by_trace[row["trace"]].append(row)
        if row["phase"] == "response_start":
            responses[row.get("correlation_id")] = row
        if row["phase"] == "audit_batch":
            for cid in row["correlations"]:
                audit_members[cid] = row["trace"]
    phases = collections.defaultdict(list)
    selected = []
    for row in ledger:
        if row["kind"] != "save" or not any(
            row["start_epoch"] < c["completed_epoch"] and row["end_epoch"] > c["started_epoch"]
            for c in trial["cycles"]
        ):
            continue
        selected.append(row)
        response = responses.get(row["correlation_id"])
        if response is None:
            continue
        entries = by_trace[response["trace"]]
        sums = collections.defaultdict(float)
        for entry in entries:
            sums[entry["phase"]] += entry["milliseconds"]
        for name, value in sums.items():
            phases[name].append(value)
        audit = by_trace.get(audit_members.get(row["correlation_id"]), [])
        audit_sums = collections.defaultdict(float)
        for entry in audit:
            audit_sums[entry["phase"]] += entry["milliseconds"]
        for name, value in audit_sums.items():
            if name != "audit_batch":
                phases["shared_audit_batch_" + name].append(value)
        if audit:
            phases["audit_queue_batching_and_wakeup"].append(
                max(0, sums["audit_wait_total"] - audit_sums["session_commit"])
            )
        phases["client_minus_response_start"].append(
            max(0, row["milliseconds"] - response["milliseconds"])
        )
    output = {
        "image": trial["image"],
        "fixture": trial["fixture"],
        "workload": trial["workload"],
        "warmup_saves_per_editor": trial["warmup_saves_per_editor"],
        "generation_active": trial["generation_active"],
        "endpoint": "PATCH /api/reports/{own_report_id}",
        "backup_active_saves": distribution([r["milliseconds"] for r in selected]),
        "failed_saves": sum(r["status"] != 200 for r in selected),
        "phase_totals_per_request": {k: distribution(v) for k, v in sorted(phases.items())},
        "notes": [
            "Stages overlap; percentile values cannot be added.",
            "Audit batch timing is shared by all batch members; audit residual includes queue, grouping delay and wakeup.",
            "SQLite commit includes fsync and any synchronous checkpoint; statement time includes lock waits.",
            "Host disk counters include unrelated services. Cgroup counters are specific to the trial container.",
        ],
    }
    storage = path.with_suffix(".storage.jsonl")
    if storage.exists():
        counters = [json.loads(x) for x in storage.read_text().splitlines()]
        counters = [
            r
            for r in counters
            if any(
                c["started_epoch"] <= r["epoch"] <= c["completed_epoch"] for c in trial["cycles"]
            )
        ]
        if len(counters) > 1:
            first, last = counters[0], counters[-1]
            elapsed = last["epoch"] - first["epoch"]

            def pressure(row, name):
                return {
                    line.split()[0]: int(line.split("total=")[1]) for line in row[name].splitlines()
                }

            output["storage"] = {"sample_count": len(counters), "seconds": elapsed}
            for name in ("io.pressure", "cpu.pressure"):
                before, after = pressure(first, name), pressure(last, name)
                output["storage"][name + "_stall_percent"] = {
                    k: (after[k] - before[k]) / (elapsed * 10000) for k in before
                }
            disks = {}
            for row in (first, last):
                disks[row["epoch"]] = {
                    r.split()[2]: [int(x) for x in r.split()[3:]] for r in row["host_diskstats"]
                }
            output["storage"]["host_disks"] = {}
            for disk, before in disks[first["epoch"]].items():
                after = disks[last["epoch"]][disk]
                delta = [a - b for a, b in zip(after, before)]
                operations = delta[0] + delta[4]
                output["storage"]["host_disks"][disk] = {
                    "read_bytes": delta[2] * 512,
                    "write_bytes": delta[6] * 512,
                    "mean_read_write_await_ms": (delta[3] + delta[7]) / operations
                    if operations
                    else None,
                    "busy_percent": delta[9] / (elapsed * 10),
                }
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(analyze(args.trial), indent=2) + "\n")


if __name__ == "__main__":
    main()
