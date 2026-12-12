"""Frozen factual snapshots and conservative, deterministic publication checks.

Numeric claims require an exact source passage/row citation. Calculations and
rounding that cannot be reproduced from one passage remain unresolved, never
silently approved by a model.
"""

import hashlib
import json
import re
from pathlib import Path

from app.config import get_settings
from app.models import DbConnection, Document, SavedQuery, UploadedFile

from .context import all_example_source_ids, build_context_pack
from .db_connector import run_query
from .docs import read_upload_text
from .ingestion import contained


def snapshot_sources(db, report):
    from app.security import validate_selections

    validate_selections(db, report)
    sources = []
    bindings = []
    errors = []
    file_ids = json.loads(report.file_ids_json or "[]")
    query_ids = json.loads(report.query_ids_json or "[]")
    for fid in file_ids:
        row = db.get(UploadedFile, fid)
        bindings.append({"kind": "uploaded_files", "id": fid})
        try:
            text = read_upload_text(contained(Path(row.stored_path), get_settings().uploads_dir))
            for i, passage in enumerate(text.splitlines(), 1):
                if passage.strip():
                    sources.append(
                        {"kind": "file", "id": fid, "locator": f"line:{i}", "text": passage}
                    )
        except Exception:
            errors.append(f"file:{fid}:unavailable")
    for qid in query_ids:
        query = db.get(SavedQuery, qid)
        conn = db.get(DbConnection, query.connection_id)
        bindings.extend(
            [{"kind": "saved_queries", "id": qid}, {"kind": "db_connections", "id": conn.id}]
        )
        if query.purpose == "examples":
            continue
        try:
            data = run_query(conn, query.sql_text, limit=200)
            if data["truncated"]:
                errors.append(f"query:{qid}:truncated")
            for i, row in enumerate(data["rows"], 1):
                sources.append(
                    {
                        "kind": "query",
                        "id": qid,
                        "locator": f"row:{i}",
                        "columns": data["columns"],
                        "values": row,
                        "text": "; ".join(f"{k}={v}" for k, v in row.items()),
                    }
                )
        except Exception:
            errors.append(f"query:{qid}:unavailable")
    ex_files, ex_docs, ex_queries = (
        all_example_source_ids(db)
        if report.use_all_examples
        else (
            json.loads(report.example_file_ids_json or "[]"),
            json.loads(report.document_ids_json or "[]"),
            [qid for qid in query_ids if db.get(SavedQuery, qid).purpose in ("examples", "both")],
        )
    )
    for kind, ids in [
        ("uploaded_files", ex_files),
        ("documents", ex_docs),
        ("saved_queries", ex_queries),
    ]:
        bindings.extend({"kind": kind, "id": i} for i in ids)
    for qid in ex_queries:
        q = db.get(SavedQuery, qid)
        bindings.append({"kind": "db_connections", "id": q.connection_id})
    # Factual queries above are executed once; build examples independently.
    pack = build_context_pack(
        db,
        file_ids_json="[]",
        query_ids_json=json.dumps(ex_queries),
        document_ids_json=report.document_ids_json,
        example_file_ids_json=report.example_file_ids_json,
        use_all_examples=report.use_all_examples,
        brief=report.brief,
        title=report.title,
    )
    for i, source in enumerate(sources, 1):
        source["citation"] = f"S{i}"
    pack["results_context"] = (
        "\n\n".join(
            f"[{s['citation']}] {s['kind']}:{s['id']} {s['locator']}\n{s['text']}" for s in sources
        )
        or "_(no results context attached)_"
    )
    # Preserve metric-table deterministic coverage while row locators remain available.
    for qid in query_ids:
        rows = [s for s in sources if s["kind"] == "query" and s["id"] == qid]
        if rows:
            cols = rows[0]["columns"]
            pack["results_context"] += (
                "\n\n| "
                + " | ".join(cols)
                + " |\n| "
                + " | ".join("---" for _ in cols)
                + " |\n"
                + "\n".join(
                    "| " + " | ".join(str(r["values"].get(c, "")) for c in cols) + " |"
                    for r in rows
                )
            )
    if "[INCOMPLETE EVIDENCE" in pack["examples"]:
        errors.append("example_query:unavailable")
    payload = {"sources": sources, "bindings": bindings, "errors": errors, "pack": pack}
    payload["digest"] = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return payload


def check_snapshot_access(db, snapshot, seen=None):
    seen = set() if seen is None else seen
    models = {
        "uploaded_files": UploadedFile,
        "saved_queries": SavedQuery,
        "documents": Document,
        "db_connections": DbConnection,
    }
    for source in snapshot.get("bindings", []):
        row = db.get(models[source["kind"]], source["id"])
        if not row:
            from fastapi import HTTPException

            raise HTTPException(403, "Snapshot source access was revoked; artifacts are withheld")
        if isinstance(row, Document) and row.source_revision_id:
            archive_revision(db, row, seen)


def archive_revision(db, document, seen=None):
    """An explicit archive share permits its exact revision, subject to all source grants.

    This is the single narrow read outside revision workspace scope; access to the
    document is checked first and immutable provenance must match it.
    """
    from fastapi import HTTPException
    from sqlalchemy.orm import Session

    from app.db.session import get_engine
    from app.models import ReportRevision

    if not db.get(Document, document.id):
        raise HTTPException(403, "Archived document unavailable")
    with Session(get_engine()) as raw:
        revision = raw.get(ReportRevision, document.source_revision_id)
        if (
            not revision
            or revision.workspace_id != document.workspace_id
            or revision.report_id != document.source_report_id
        ):
            raise HTTPException(403, "Archived revision unavailable")
        seen = set() if seen is None else seen
        if revision.id in seen:
            return revision
        seen.add(revision.id)
        check_snapshot_access(db, json.loads(revision.snapshot_json), seen)
        return revision


_NUM = re.compile(r"(?<![\w])[-+]?\d+(?:[.,]\d+)*(?:%|\b)")
_CITE = re.compile(r"\[(S\d+)\]")


def validate_claims(body, snapshot):
    issues = []
    claims = []

    def issue(code, message):
        issues.append(
            {"severity": "error", "category": "evidence", "code": code, "message": message}
        )

    if not snapshot.get("digest"):
        issue("missing_snapshot", "Capture evidence before submitting this revision for review.")
    if snapshot.get("errors"):
        issue(
            "incomplete_evidence",
            "Inputs failed or were truncated; refresh the evidence after correcting inputs.",
        )
    if re.search(r"<\s*/?\s*[a-z][^>]*>|!\[|\]\s*\(\s*(?:javascript|data|vbscript):", body, re.I):
        issue(
            "active_content",
            "Remove raw HTML, active links and Markdown images before publication; use the validated theme image facility.",
        )
    if snapshot.get("digest"):
        canonical = {k: v for k, v in snapshot.items() if k != "digest"}
        if (
            hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
            != snapshot["digest"]
        ):
            issue("snapshot_integrity", "Snapshot digest mismatch; capture evidence again.")
    sources = {s["citation"]: s for s in snapshot.get("sources", [])}
    for cite in _CITE.findall(body):
        if cite not in sources:
            issue("broken_citation", f"Citation [{cite}] is not in this revision snapshot.")
    for i, line in enumerate(body.splitlines(), 1):
        stripped = _CITE.sub("", line)
        if not stripped.strip():
            continue
        numbers = _NUM.findall(stripped)
        if not numbers:
            continue
        cited = [sources[c] for c in _CITE.findall(line) if c in sources]
        status = "unresolved"
        if not cited:
            issue("uncited_figure", f"Line {i}: numeric claim requires a source citation.")
        else:
            # Keep value, metric label, unit and period together, avoiding repeated-number matches.
            matching = []
            for source in cited:
                available = _NUM.findall(source["text"])
                values = source.get("values", {})
                tokens = [
                    str(values[k])
                    for k in ("metric", "unit", "period")
                    if values.get(k) is not None
                ]

                def norm(v):
                    return re.sub(r"[^a-z0-9%]+", " ", v.casefold()).strip()

                # More than one non-period numeric column needs exact row syntax so
                # numerator/denominator and repeated values cannot silently exchange roles.
                numeric_columns = [
                    k
                    for k, v in values.items()
                    if k not in ("period", "metric", "unit") and isinstance(v, (int, float))
                ]
                if len(numeric_columns) > 1 and norm(stripped) != norm(source["text"]):
                    continue
                if all(n in available for n in numbers) and all(
                    norm(t) in norm(stripped) for t in tokens
                ):
                    if values or norm(stripped) in norm(source["text"]):
                        matching.append(source)
            if matching:
                status = "supported"
            else:
                status = "conflicting"
                issue(
                    "conflicting_figure",
                    f"Line {i}: figure, metric, unit or period does not match the cited passage. Calculations/rounding require an explicit source result.",
                )
        claims.append({"line": i, "status": status, "citations": _CITE.findall(line)})
    headings = [
        re.sub(r"^#+\s*", "", line).strip().lower()
        for line in body.splitlines()
        if line.startswith("#")
    ]
    if len(headings) != len(set(headings)):
        issue("repeated_section", "Repeated section heading requires review.")
    if not body.strip():
        issue("empty_body", "A report body is required.")
    return {
        "ok": not issues,
        "issues": issues,
        "claims": claims,
        "checks_run": [
            "snapshot_integrity",
            "source_citations",
            "numeric_passage_match",
            "unit_period_metric_match",
            "repeated_sections",
        ],
        "limitations": [
            "Qualitative claims require human review.",
            "Calculated/rounded values require a reproducible source query result.",
        ],
    }


def publication_checks(body, snapshot):
    result = validate_claims(body, snapshot)
    from .pipeline import collect_deterministic_check_issues

    pack = snapshot.get("pack", {})
    checks = collect_deterministic_check_issues(
        body=body,
        brief=pack.get("brief", ""),
        results_context=pack.get("results_context", ""),
        examples=pack.get("examples", ""),
        style_notes="",
        style_notes_stale=False,
    )
    result["issues"].extend(
        i
        for i in checks
        if i["severity"] == "error" or i["code"] in ("example_bleed", "duplicate_results_section")
    )
    result["ok"] = not result["issues"]
    result["checks_run"].append("existing_pipeline_fact_and_structure_checks")
    return result
