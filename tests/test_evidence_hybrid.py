"""Optional encoder safety and rank identity; no embedding dependencies required."""

import hashlib
import json
import math
import os
import threading
from pathlib import Path

import pytest
from app.services import evidence_hybrid as h


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    for key in (
        "OFC_EVIDENCE_HYBRID",
        "OFC_EVIDENCE_ENCODER_PATH",
        "OFC_EVIDENCE_ENCODER_MANIFEST",
        "OFC_EVIDENCE_ENCODER_MANIFEST_SHA256",
    ):
        monkeypatch.delenv(key, raising=False)
    h.evict_all()
    yield
    h.evict_all()


@pytest.fixture
def artifact(tmp_path, monkeypatch):
    root = tmp_path / "encoder"
    root.mkdir()
    (root / "1_Pooling").mkdir()
    values = {
        "modules.json": [{"path": path, "type": kind} for path, kind in h._MODULES],
        "config.json": {"architectures": ["BertModel"], "model_type": "bert", "hidden_size": 384},
        "tokenizer_config.json": {"tokenizer_class": "BertTokenizer", "model_max_length": 256},
        "config_sentence_transformers.json": {"prompts": {"document": "", "query": ""}},
    }
    for name in h._FILES:
        (root / name).write_text(json.dumps(values.get(name, {})))
    manifest_path = tmp_path / "manifest.json"

    def seal():
        manifest = {
            "schema_version": 1,
            "encoder": "helix-embed-local-tuned",
            "dimensions": 384,
            "files": {
                name: {
                    "size_bytes": (root / name).stat().st_size,
                    "sha256": hashlib.sha256((root / name).read_bytes()).hexdigest(),
                }
                for name in h._FILES
            },
        }
        manifest_path.write_text(json.dumps(manifest))
        monkeypatch.setenv(
            "OFC_EVIDENCE_ENCODER_MANIFEST_SHA256",
            hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        )

    seal()
    monkeypatch.setenv("OFC_EVIDENCE_HYBRID", "true")
    monkeypatch.setenv("OFC_EVIDENCE_ENCODER_PATH", str(root))
    monkeypatch.setenv("OFC_EVIDENCE_ENCODER_MANIFEST", str(manifest_path))
    monkeypatch.setattr(h, "_dependencies_available", lambda: True)
    return root, manifest_path, seal


def passage(n, text=None):
    return {
        "citation": f"S{n}",
        "kind": "file",
        "id": 1,
        "locator": f"line:{n}",
        "text": text or f"Synthetic passage {n}",
    }


def record(source, vector):
    return source["citation"], h._fingerprint(source), vector


class FakeModel:
    def __init__(self):
        self.calls = []

    def encode(self, texts, **kwargs):
        self.calls.append(len(texts))
        assert kwargs["device"] == "cpu"
        assert kwargs["normalize_embeddings"]
        return [[1.0] + [0.0] * 383 for _ in texts]


def ready_model(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(h, "_get_model", lambda root: model)
    return model


def test_disabled_does_not_inspect_artifact_or_import_optional_libraries(monkeypatch):
    def forbidden():
        raise AssertionError("must not inspect or import")

    monkeypatch.setattr(h, "_verified_artifact", forbidden)
    monkeypatch.setattr(h, "_dependencies_available", forbidden)
    assert h.hybrid_status() == (False, h.DISABLED)
    assert h.hybrid_rank((1, 1, "digest", "v1"), [], "query", []) == ([], h.DISABLED)


def test_missing_or_unpinned_artifact_has_safe_message(monkeypatch, tmp_path):
    monkeypatch.setenv("OFC_EVIDENCE_HYBRID", "true")
    monkeypatch.setenv("OFC_EVIDENCE_ENCODER_PATH", str(tmp_path / "synthetic-secret"))
    assert h.hybrid_status() == (False, h.INVALID)


def test_verified_artifact_does_not_mean_dependencies_available(artifact, monkeypatch):
    assert h.hybrid_status() == (True, None)
    monkeypatch.setattr(h, "_dependencies_available", lambda: False)
    assert h.hybrid_status() == (False, h.DEPENDENCIES)


@pytest.mark.parametrize(
    "mutation", ["missing", "corrupt", "pickle", "symlink", "module", "auto_map"]
)
def test_rejects_missing_changed_or_unsafe_files(artifact, mutation):
    root, _, seal = artifact
    assert h.hybrid_status() == (True, None)
    if mutation == "missing":
        (root / "tokenizer.json").unlink()
    elif mutation == "corrupt":
        path = root / "model.safetensors"
        before = path.stat()
        path.write_text("[]")  # same size and restored mtime still changes ctime
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    elif mutation == "pickle":
        (root / "pytorch_model.bin").write_bytes(b"not a model")
    elif mutation == "symlink":
        (root / "unlisted").symlink_to(root / "README.md")
    elif mutation == "module":
        modules = json.loads((root / "modules.json").read_text())
        modules[0]["type"] = "evil.download.RemoteModel"
        (root / "modules.json").write_text(json.dumps(modules))
        seal()
    else:
        (root / "sentence_bert_config.json").write_text('{"auto_map": {}}')
        seal()
    assert h.hybrid_status() == (False, h.INVALID)
    assert h.cache_metrics()["entries"] == 0


def test_manifest_itself_must_match_operator_pin(artifact):
    _, manifest, _ = artifact
    manifest.write_text(manifest.read_text() + " ")
    assert h.hybrid_status() == (False, h.INVALID)


def test_missing_middle_and_reordered_vectors_remain_attached_to_their_citations():
    sources = [passage(1), passage(2), passage(3)]
    # The upstream filtered-row/original-chunk bug would attribute S3's vector to S2.
    records = [record(sources[2], [1, 0]), record(sources[0], [0, 1])]
    result = h.dense_rank(sources, records, [1, 0], dimensions=2)
    assert [s["citation"] for s, _ in result] == ["S3"]
    assert result[0][0]["locator"] == "line:3"
    assert h.dense_rank(sources, list(reversed(records)), [1, 0], dimensions=2) == result


@pytest.mark.parametrize(
    "problem", ["duplicate", "foreign", "stale", "dimension", "nan", "inf", "zero"]
)
def test_bad_vectors_fail_closed(problem):
    source = passage(1)
    records = [record(source, [1, 0])]
    if problem == "duplicate":
        records += records
    elif problem == "foreign":
        records = [record(passage(99), [1, 0])]
    elif problem == "stale":
        records = [record(passage(1, "Changed immutable passage"), [1, 0])]
    else:
        vector = {"dimension": [1], "nan": [math.nan, 0], "inf": [math.inf, 0], "zero": [0, 0]}[
            problem
        ]
        records = [record(source, vector)]
    with pytest.raises(ValueError):
        h.dense_rank([source], records, [1, 0], dimensions=2)


def test_normalized_similarity_rrf60_and_deterministic_ties():
    one, two = passage(1), passage(2)
    records = [record(two, [20, 0]), record(one, [2, 0])]
    dense = h.dense_rank([two, one], records, [4, 0], dimensions=2)
    assert [s["citation"] for s, _ in dense] == ["S1", "S2"]
    fused = h.reciprocal_rank_fusion([(two, 10), (one, 1)], dense)
    assert fused[0][0] == one
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62)


def test_diversification_is_explicit_and_handles_sql_rows():
    sources = [dict(passage(n), kind="query", id=1, locator=f"row:{n}") for n in range(1, 7)]
    sources += [dict(passage(7), id=2)]
    ranked = [(source, 1) for source in sources]
    assert [s["citation"] for s, _ in ranked[:5]] == ["S1", "S2", "S3", "S4", "S5"]
    assert [s["citation"] for s, _ in h.diversify(ranked)] == ["S1", "S7", "S2", "S3", "S4"]


def test_cache_scope_bytes_expiry_and_explicit_eviction(artifact, monkeypatch):
    model = ready_model(monkeypatch)
    sources = [passage(1), passage(2)]
    key = (1, 10, "digest", "v1")
    assert h.hybrid_rank(key, sources, "query", [])[1] is None
    assert model.calls == [2, 1]
    assert h.hybrid_rank(key, sources, "different query", [])[1] is None
    assert model.calls == [2, 1, 1]
    entry = next(iter(h._CACHE.values()))
    assert entry[2][0][2].itemsize == 4
    assert sources[0]["text"] not in repr(entry)
    for newkey in [
        (2, 10, "digest", "v1"),
        (1, 11, "digest", "v1"),
        (1, 10, "digest2", "v1"),
        (1, 10, "digest", "v2"),
    ]:
        assert h.hybrid_rank(newkey, sources, "query", [])[1] is None
    assert h.cache_metrics()["entries"] == 4
    assert key + (os.environ["OFC_EVIDENCE_ENCODER_MANIFEST_SHA256"],) not in h._CACHE
    h.evict_revision(10, 1)
    assert h.cache_metrics()["entries"] == 2
    assert any(k[0] == 2 and k[1] == 10 for k in h._CACHE)
    now = h.time.monotonic()
    monkeypatch.setattr(h.time, "monotonic", lambda: now + 301)
    assert h.cache_metrics()["entries"] == 0


def test_changed_source_cannot_reuse_wrong_digest_and_disable_clears(artifact, monkeypatch):
    model = ready_model(monkeypatch)
    key = (1, 1, "digest", "v1")
    assert h.hybrid_rank(key, [passage(1)], "query", [])[1] is None
    assert h.hybrid_rank(key, [passage(1, "Changed source")], "query", [])[1] is None
    assert model.calls == [1, 1, 1, 1]
    monkeypatch.setenv("OFC_EVIDENCE_HYBRID", "false")
    assert h.hybrid_status() == (False, h.DISABLED)
    assert h.cache_metrics()["entries"] == 0


def test_library_failure_never_exposes_paths_queries_or_credential_values(
    artifact, monkeypatch, capsys
):
    class Broken:
        def encode(self, *args, **kwargs):
            raise RuntimeError("synthetic-credential-DO-NOT-PRINT sensitive query /secret/model")

    monkeypatch.setattr(h, "_get_model", lambda root: Broken())
    result = h.hybrid_rank((1, 1, "digest", "v1"), [passage(1)], "sensitive query", [])
    assert result == ([], h.FAILED)
    output = capsys.readouterr()
    assert "synthetic-credential" not in repr(result) + output.out + output.err
    assert h.cache_metrics()["entries"] == 0


def test_partial_runtime_batch_and_artifact_change_during_inference_fail_closed(
    artifact, monkeypatch
):
    root, _, _ = artifact

    class Partial(FakeModel):
        def encode(self, texts, **kwargs):
            return super().encode(texts, **kwargs)[:-1]

    monkeypatch.setattr(h, "_get_model", lambda root: Partial())
    assert h.hybrid_rank((1, 1, "digest", "v1"), [passage(1)], "query", []) == (
        [],
        h.FAILED,
    )

    class ChangesArtifact(FakeModel):
        def encode(self, texts, **kwargs):
            vectors = super().encode(texts, **kwargs)
            (root / "model.safetensors").write_text("[]")
            return vectors

    monkeypatch.setattr(h, "_get_model", lambda root: ChangesArtifact())
    assert h.hybrid_rank((1, 1, "digest", "v1"), [passage(1)], "query", []) == (
        [],
        h.FAILED,
    )
    assert h.cache_metrics()["entries"] == 0


def test_direct_availability_does_not_wait_for_encoder(artifact):
    assert h.hybrid_status() == (True, None)
    held, release = threading.Event(), threading.Event()

    def hold():
        with h._LOCK:
            held.set()
            release.wait(5)

    worker = threading.Thread(target=hold)
    worker.start()
    assert held.wait(1)
    try:
        assert h.hybrid_status() == (True, None)
    finally:
        release.set()
        worker.join(1)


def test_checked_in_manifest_pins_the_expected_helix_commit():
    path = Path(__file__).parents[1] / "docs/evidence-pilot/helix-encoder-manifest.json"
    manifest = json.loads(path.read_text())
    assert manifest["upstream_commit"] == "58f7f9d336f70044ae9132a894445e6122db1ed8"
    assert set(manifest["files"]) == h._FILES
    assert sum(file["size_bytes"] for file in manifest["files"].values()) == 91588679
