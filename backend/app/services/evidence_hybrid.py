"""Optional offline CPU retrieval; no generator, external service, or fallback model.

Reciprocal rank fusion and diversification adapted from Helix at 58f7f9d,
Copyright (c) 2026 Tim Eriksson, MIT (see third_party/HELIX-LICENSE).
Caller authorizes the frozen revision before and after ranking. This module
never reads the source store or caches permissions, queries or source text.
"""

import hashlib
import importlib.util
import json
import math
import os
import threading
import time
from array import array
from collections import OrderedDict
from pathlib import Path

DISABLED = "Hybrid is disabled"
INVALID = "The configured local encoder is missing, changed, or invalid"
DEPENDENCIES = "The optional local encoder dependencies are unavailable"
FAILED = "The local encoder could not complete this search"
TTL_SECONDS = 300
MAX_ENTRIES = 4
MAX_PASSAGES = 5000
DIMENSIONS = 384
MAX_ARTIFACT_BYTES = 128 * 1024 * 1024
_LOCK = threading.RLock()
_MODEL = None
_VERIFIED = None
_CACHE = OrderedDict()
_LAST_STATUS = (False, DISABLED)
_METRICS = {"index_builds": 0, "cache_hits": 0, "last_build_ms": 0, "last_vector_count": 0}
_FILES = {
    "1_Pooling/config.json",
    "README.md",
    "config.json",
    "config_sentence_transformers.json",
    "model.safetensors",
    "modules.json",
    "sentence_bert_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
}
_MODULES = [
    ("", "sentence_transformers.base.modules.transformer.Transformer"),
    ("1_Pooling", "sentence_transformers.sentence_transformer.modules.pooling.Pooling"),
    ("2_Normalize", "sentence_transformers.sentence_transformer.modules.normalize.Normalize"),
]


def _clear():
    global _MODEL, _VERIFIED
    _CACHE.clear()
    _MODEL = None
    _VERIFIED = None


def evict_all():
    with _LOCK:
        _clear()


def cache_metrics():
    """Only counts and timings; never source/query/vector content."""
    with _LOCK:
        _prune()
        return {
            **_METRICS,
            "entries": len(_CACHE),
            "cached_vectors": sum(len(entry[2]) for entry in _CACHE.values()),
        }


def evict_revision(revision_id, workspace_id):
    """Called by the authorized retrieval layer on missing/revoked revisions."""
    with _LOCK:
        for key in list(_CACHE):
            if key[0] == workspace_id and key[1] == revision_id:
                del _CACHE[key]


def _prune():
    now = time.monotonic()
    for key in list(_CACHE):
        if now - _CACHE[key][0] >= TTL_SECONDS:
            del _CACHE[key]


def _sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_configs(root):
    modules = _json(root / "modules.json")
    if [(m["path"], m["type"]) for m in modules] != _MODULES:
        raise ValueError("unsupported modules")
    config = _json(root / "config.json")
    tokenizer = _json(root / "tokenizer_config.json")
    st = _json(root / "config_sentence_transformers.json")
    if (
        config.get("architectures") != ["BertModel"]
        or config.get("model_type") != "bert"
        or config.get("hidden_size") != DIMENSIONS
        or tokenizer.get("tokenizer_class") != "BertTokenizer"
        or tokenizer.get("model_max_length") != 256
        or st.get("prompts") != {"document": "", "query": ""}
        or st.get("default_prompt_name") is not None
    ):
        raise ValueError("unsupported architecture")
    # Do not let trusted library loaders dispatch a model-supplied Python module.
    for name in _FILES:
        if name.endswith(".json"):
            encoded = (root / name).read_text(encoding="utf-8")
            if any(key in encoded for key in ('"auto_map"', '"trust_remote_code"')):
                raise ValueError("custom code is unsupported")


def _verified_artifact():
    """Hash pinned bytes on first use and after any file metadata change.

    A manifest hash is operator configuration, not a claim that the artifact's
    provenance or redistribution rights were independently verified.
    """
    global _VERIFIED, _MODEL
    expected = os.getenv("OFC_EVIDENCE_ENCODER_MANIFEST_SHA256", "")
    manifest_path = Path(os.getenv("OFC_EVIDENCE_ENCODER_MANIFEST", ""))
    root = Path(os.getenv("OFC_EVIDENCE_ENCODER_PATH", ""))
    if (
        len(expected) != 64
        or any(c not in "0123456789abcdef" for c in expected)
        or not root.is_absolute()
        or root.is_symlink()
        or not root.is_dir()
        or not manifest_path.is_absolute()
        or manifest_path.is_symlink()
        or manifest_path.stat().st_size > 65536
        or _sha(manifest_path) != expected
    ):
        raise ValueError("invalid configuration")
    manifest = _json(manifest_path)
    files = manifest["files"]
    if (
        manifest["schema_version"] != 1
        or manifest["dimensions"] != DIMENSIONS
        or manifest["encoder"] != "helix-embed-local-tuned"
        or set(files) != _FILES
    ):
        raise ValueError("unsupported manifest")
    actual = set()
    metadata = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("symlink artifact")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            if name not in files:
                raise ValueError("unexpected artifact")
            actual.add(name)
            stat = path.stat()
            metadata.append(
                (name, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            )
            if stat.st_size != files[name]["size_bytes"]:
                raise ValueError("size changed")
    if actual != _FILES or sum(row[3] for row in metadata) > MAX_ARTIFACT_BYTES:
        raise ValueError("missing or oversized artifact")
    signature = (str(root.resolve()), expected, tuple(metadata))
    if _VERIFIED is None or _VERIFIED != signature:
        _CACHE.clear()
        _MODEL = None
        for name, details in files.items():
            if _sha(root / name) != details["sha256"]:
                raise ValueError("digest changed")
        _safe_configs(root)
        _VERIFIED = signature
    return root, expected


def _dependencies_available():
    return all(
        importlib.util.find_spec(name) is not None
        for name in ("sentence_transformers", "torch", "numpy")
    )


def hybrid_status():
    global _LAST_STATUS
    enabled = os.getenv("OFC_EVIDENCE_HYBRID", "").lower() == "true"
    # Direct navigation must not queue behind a cold model load or vector build.
    # Availability is advisory; hybrid_rank verifies the artifact again.
    if not _LOCK.acquire(blocking=False):
        return _LAST_STATUS if enabled else (False, DISABLED)
    try:
        _prune()
        if not enabled:
            _clear()
            _LAST_STATUS = (False, DISABLED)
            return _LAST_STATUS
        try:
            _verified_artifact()
            if not _dependencies_available():
                _clear()
                _LAST_STATUS = (False, DEPENDENCIES)
                return _LAST_STATUS
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError):
            _clear()
            _LAST_STATUS = (False, INVALID)
            return _LAST_STATUS
        _LAST_STATUS = (True, None)
        return _LAST_STATUS
    finally:
        _LOCK.release()


def _get_model(root):
    global _MODEL
    if _MODEL is None:
        # Dependencies are deliberately absent from the core installation.
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(2)
        _MODEL = SentenceTransformer(
            str(root),
            device="cpu",
            local_files_only=True,
            trust_remote_code=False,
            model_kwargs={"use_safetensors": True, "local_files_only": True},
            processor_kwargs={"local_files_only": True},
        )
        _MODEL.max_seq_length = 256
    return _MODEL


def _encode(model, texts):
    return model.encode(
        texts,
        batch_size=32,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
        device="cpu",
    )


def _stable(source):
    return source["kind"], source["id"], int(source["locator"].split(":")[1])


def _fingerprint(source):
    return hashlib.sha256(
        json.dumps(
            [source["citation"], source["kind"], source["id"], source["locator"], source["text"]],
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
    ).hexdigest()


def _unit(vector, dimensions):
    if len(vector) != dimensions:
        raise ValueError("vector dimension mismatch")
    values = tuple(float(v) for v in vector)
    if not all(math.isfinite(v) for v in values):
        raise ValueError("nonfinite vector")
    norm = math.sqrt(sum(v * v for v in values))
    if norm <= 0 or not math.isfinite(norm):
        raise ValueError("zero vector")
    return tuple(v / norm for v in values)


def dense_rank(sources, records, query_vector, dimensions=DIMENSIONS):
    """Rank explicit (citation, frozen-passage digest, vector) records.

    Missing vectors are skipped, reordered vectors remain aligned, and stale,
    duplicate or invalid vectors fail closed rather than being misattributed.
    """
    by_id = {source["citation"]: source for source in sources}
    if len(by_id) != len(sources):
        raise ValueError("duplicate citation")
    query = _unit(query_vector, dimensions)
    seen = set()
    ranked = []
    for citation, fingerprint, vector in records:
        if citation in seen or citation not in by_id:
            raise ValueError("duplicate or foreign vector")
        source = by_id[citation]
        if fingerprint != _fingerprint(source):
            raise ValueError("stale vector")
        seen.add(citation)
        unit = _unit(vector, dimensions)
        score = sum(a * b for a, b in zip(unit, query, strict=True))
        if score > 0.05:
            ranked.append((source, score))
    return sorted(ranked, key=lambda pair: (-pair[1], _stable(pair[0])))


def reciprocal_rank_fusion(keyword, dense):
    by_id, scores = {}, {}
    for ranking in (keyword, dense):
        seen = set()
        for position, (source, _) in enumerate(ranking):
            citation = source["citation"]
            if citation in seen:
                raise ValueError("duplicate ranking")
            seen.add(citation)
            by_id[citation] = source
            scores[citation] = scores.get(citation, 0) + 1 / (60 + position + 1)
    return sorted(
        [(by_id[c], score) for c, score in scores.items()],
        key=lambda pair: (-pair[1], _stable(pair[0])),
    )


def diversify(ranked, limit=5):
    """Evaluation-only document diversification; default ranking does not use it."""
    seen, first, extra = set(), [], []
    for pair in ranked:
        source = pair[0]
        key = source["kind"], source["id"]
        (extra if key in seen else first).append(pair)
        seen.add(key)
    return (first + extra)[: max(0, limit)]


def hybrid_rank(key, sources, query, keyword):
    with _LOCK:
        available, reason = hybrid_status()
        if not available:
            return [], reason
        try:
            if len(key) != 4 or len(sources) > MAX_PASSAGES:
                raise ValueError("index budget exceeded")
            root, identity = _verified_artifact()
            cache_key = (*key, identity)
            model = _get_model(root)
            entry = _CACHE.get(cache_key)
            fingerprints = tuple(_fingerprint(source) for source in sources)
            if entry is not None and entry[1] != fingerprints:
                # Even a caller-supplied wrong digest cannot reuse another corpus.
                del _CACHE[cache_key]
                entry = None
            if entry is None:
                started = time.monotonic()
                vectors = _encode(model, [source["text"] for source in sources]) if sources else []
                if len(vectors) != len(sources):
                    raise ValueError("incomplete vector batch")
                records = tuple(
                    (source["citation"], fp, array("f", _unit(vec, DIMENSIONS)))
                    for source, fp, vec in zip(sources, fingerprints, vectors, strict=True)
                )
                entry = (time.monotonic(), fingerprints, records)
                _CACHE[cache_key] = entry
                _METRICS["index_builds"] += 1
                _METRICS["last_build_ms"] = round((time.monotonic() - started) * 1000, 3)
                _METRICS["last_vector_count"] = len(records)
                while len(_CACHE) > MAX_ENTRIES:
                    _CACHE.popitem(last=False)
            else:
                _METRICS["cache_hits"] += 1
            _CACHE.move_to_end(cache_key)
            query_vectors = _encode(model, [query])
            if len(query_vectors) != 1:
                raise ValueError("invalid query vector")
            dense = dense_rank(sources, entry[2], query_vectors[0])
            # Recheck files after inference as well; do not serve a changed artifact.
            if (
                os.getenv("OFC_EVIDENCE_HYBRID", "").lower() != "true"
                or _verified_artifact()[1] != identity
            ):
                raise ValueError("encoder changed during search")
            return reciprocal_rank_fusion(keyword, dense), None
        except Exception:
            # Library exceptions can include model paths or source text. Return a
            # fixed message and retain neither failed vectors nor encoder state.
            _clear()
            return [], FAILED
