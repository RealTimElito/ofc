"""Read-only retrieval over one authorized, integrity-checked frozen revision.

No persistent index, source reads, SQL execution or model calls in the baseline.
BM25+ uses positive IDF so common terms remain useful in small revision corpora.
Hybrid ranking is optional and cannot change editorial decisions.
"""

import hashlib
import json
import logging
import math
import re
import threading
import time
from collections import Counter

from fastapi import HTTPException

from app.models import ReportProject, ReportRevision
from app.services.evidence import _CITE, _NUM, check_snapshot_access, validate_claims

RANKING_VERSION = "ofc-bm25-positive-v1-rrf60"
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
MAX_PASSAGES = 5000
MAX_PASSAGE_BYTES = 65536
MAX_BODY_BYTES = 128 * 1024
SEARCH_SLOTS = threading.BoundedSemaphore(2)
TOKEN = re.compile(r"\w+", re.UNICODE)
CITATION = re.compile(r"S[1-9]\d{0,7}\Z")


def stable_key(source):
    return source["kind"], source["id"], int(source["locator"].split(":")[1])


class KeywordIndex:
    def __init__(self, sources):
        self.sources = sources
        self.terms = [Counter(TOKEN.findall(s["text"].casefold())) for s in sources]
        self.lengths = [sum(t.values()) for t in self.terms]
        self.average = sum(self.lengths) / max(len(sources), 1) or 1
        frequency = Counter(term for terms in self.terms for term in terms)
        n = len(sources)
        self.idf = {
            term: math.log(1 + (n - df + 0.5) / (df + 0.5)) for term, df in frequency.items()
        }

    def rank(self, query):
        terms = set(TOKEN.findall(query.casefold()))
        scores = []
        for source, counts, length in zip(self.sources, self.terms, self.lengths, strict=True):
            score = 0.0
            for term in terms & counts.keys():
                tf = counts[term]
                score += (
                    self.idf[term] * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * length / self.average))
                )
            if score > 0:
                scores.append((source, score))
        return sorted(scores, key=lambda pair: (-pair[1], stable_key(pair[0])))


def _unavailable(message="Frozen evidence is unavailable or corrupt"):
    raise HTTPException(409, message)


def load_revision(db, report_id, revision_id):
    report = db.get(ReportProject, report_id)
    revision = db.get(ReportRevision, revision_id)
    if not report or not revision or revision.report_id != report.id:
        raise HTTPException(404, "Report revision not found")
    # Numeric validation is intentionally conservative and can revisit citations.
    # Reject pathological pilot inputs before that work; existing editorial APIs
    # retain their behavior. Normal 1,000–1,500 word reports fit comfortably.
    body = revision.body_md
    if (
        len(body.encode()) > MAX_BODY_BYTES
        or body.count("[S") > 512
        or any(len(line) > 8192 or line.count("[S") > 32 for line in body.splitlines())
    ):
        raise HTTPException(413, "Revision exceeds the pilot validation budget")
    encoded = revision.snapshot_json or "{}"
    if len(encoded.encode()) > MAX_SNAPSHOT_BYTES:
        raise HTTPException(413, "Frozen evidence exceeds the pilot's 2 MiB snapshot budget")
    try:
        snapshot = json.loads(encoded)
        if not isinstance(snapshot, dict) or not snapshot.get("digest"):
            _unavailable("This revision has no frozen evidence snapshot")
        canonical = {k: v for k, v in snapshot.items() if k != "digest"}
        if (
            hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
            != snapshot["digest"]
        ):
            _unavailable()
        values = {
            k: getattr(revision, k)
            for k in ("title", "body_md", "theme_json", "snapshot_json", "config_json")
        }
        if (
            hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
            != revision.digest
        ):
            _unavailable("Revision integrity check failed")
        sources, bindings = snapshot["sources"], snapshot["bindings"]
        if not isinstance(sources, list) or not isinstance(bindings, list):
            _unavailable()
        if len(sources) > MAX_PASSAGES or len(bindings) > MAX_PASSAGES:
            raise HTTPException(413, "Frozen evidence exceeds the pilot passage budget")
        binding_set = {(b["kind"], b["id"]) for b in bindings}
        if any(
            b["kind"] not in {"uploaded_files", "saved_queries", "db_connections", "documents"}
            for b in bindings
        ):
            _unavailable()
        seen = set()
        locators = set()
        for s in sources:
            if s["kind"] not in ("file", "query") or not isinstance(s["id"], int) or s["id"] < 1:
                _unavailable()
            kind = "uploaded_files" if s["kind"] == "file" else "saved_queries"
            prefix = "line" if s["kind"] == "file" else "row"
            if (kind, s["id"]) not in binding_set or not re.fullmatch(
                prefix + r":[1-9]\d{0,8}", s["locator"]
            ):
                _unavailable()
            if not CITATION.fullmatch(s["citation"]) or s["citation"] in seen:
                _unavailable()
            locator = (s["kind"], s["id"], s["locator"])
            if locator in locators or not isinstance(s["text"], str):
                _unavailable()
            if len(s["text"].encode()) > MAX_PASSAGE_BYTES:
                raise HTTPException(413, "A frozen passage exceeds the pilot's 64 KiB budget")
            if s["kind"] == "query" and (
                not isinstance(s.get("columns"), list)
                or not all(isinstance(c, str) for c in s["columns"])
                or not isinstance(s.get("values"), dict)
                or set(s["columns"]) != set(s["values"])
            ):
                _unavailable()
            seen.add(s["citation"])
            locators.add(locator)
    except (ValueError, KeyError, TypeError, AttributeError):
        _unavailable()
    # Upper-bound the validator's nested numeric/citation comparisons as well
    # as input bytes; repeated long sources cannot multiply otherwise small input.
    source_cost = {s["citation"]: (len(_NUM.findall(s["text"])), len(s["text"])) for s in sources}
    cost = 0
    for line in body.splitlines():
        numbers = len(_NUM.findall(_CITE.sub("", line)))
        if numbers:
            for cite in _CITE.findall(line):
                numeric, chars = source_cost.get(cite, (0, 0))
                cost += numbers * numeric + chars + len(line)
                if cost > 1_000_000:
                    raise HTTPException(413, "Revision exceeds the pilot validation work budget")
    check_snapshot_access(db, snapshot)
    return revision, snapshot


def candidate(source, sources, score=None):
    index = int(source["locator"].split(":")[1])
    context = [
        {k: s[k] for k in ("citation", "locator", "text")}
        for s in sorted(sources, key=stable_key)
        if s["kind"] == source["kind"]
        and s["id"] == source["id"]
        and abs(int(s["locator"].split(":")[1]) - index) == 1
    ]
    return {
        "citation": source["citation"],
        "kind": source["kind"],
        "source_id": source["id"],
        "locator": source["locator"],
        "text": source["text"],
        "columns": source.get("columns", []),
        "values": source.get("values", {}),
        "context": context,
        "score": score,
    }


def response(report_id, revision, snapshot, mode, candidates, available, reason):
    return {
        "contract_version": 1,
        "report_id": report_id,
        "revision": {"id": revision.id, "number": revision.number, "digest": revision.digest},
        "snapshot_digest": snapshot["digest"],
        "body_md": revision.body_md,
        "validation": validate_claims(revision.body_md, snapshot),
        "mode": mode,
        "candidates": candidates,
        "hybrid_available": available,
        "unavailable_reason": reason,
    }


def retrieve(db, report_id, revision_id, *, citation=None, query=None, mode="direct"):
    # Include metadata/direct responses and conservative validation in the limit.
    if not SEARCH_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Evidence retrieval is busy; retry shortly")
    try:
        return _retrieve(db, report_id, revision_id, citation=citation, query=query, mode=mode)
    finally:
        SEARCH_SLOTS.release()


def authorized_revision(db, report_id, revision_id):
    from app.services.evidence_hybrid import evict_revision

    try:
        return load_revision(db, report_id, revision_id)
    except HTTPException:
        evict_revision(revision_id, db.info["principal"].project_id)
        raise


def _retrieve(db, report_id, revision_id, *, citation=None, query=None, mode="direct"):
    from app.services.evidence_hybrid import hybrid_rank, hybrid_status

    started = time.monotonic()
    revision, snapshot = authorized_revision(db, report_id, revision_id)
    initial_digest = revision.digest
    sources = snapshot["sources"]
    available, reason = hybrid_status()
    results = []
    if query is None:
        if citation is not None:
            source = next((s for s in sources if s["citation"] == citation), None)
            if source is None:
                raise HTTPException(404, "Citation is not in this revision's frozen evidence")
            results = [candidate(source, sources)]
    else:
        ranked = KeywordIndex(sources).rank(query)
        if mode == "hybrid":
            if available:
                key = (revision.workspace_id, revision.id, snapshot["digest"], RANKING_VERSION)
                ranked, reason = hybrid_rank(key, sources, query, ranked)
                available = reason is None
            if not available:
                mode, ranked = "unavailable", []
        results = [candidate(source, sources, score) for source, score in ranked[:5]]
    # Auth may have changed during a slow optional index build. No cached grant is trusted.
    checked, current = authorized_revision(db, report_id, revision_id)
    if checked.digest != initial_digest or current["digest"] != snapshot["digest"]:
        _unavailable()
    logging.getLogger("ofc.evidence").info(
        json.dumps(
            {
                "event": "evidence_retrieval",
                "mode": mode,
                "passages": len(sources),
                "results": len(results),
                "duration_ms": round((time.monotonic() - started) * 1000, 3),
            }
        )
    )
    return response(report_id, revision, snapshot, mode, results, available, reason)
