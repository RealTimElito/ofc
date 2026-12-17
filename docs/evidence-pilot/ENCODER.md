# Optional Helix encoder: local pilot only

The direct and keyword modes need no embedding runtime. Hybrid is disabled by default. It neither contacts Helix's running service nor imports its generator, faithfulness filter, collection store, or fallback model loader.

This adapter uses the reciprocal-rank-fusion method (`k=60`) from `RealTimElito/helix@58f7f9d336f70044ae9132a894445e6122db1ed8`, with normalized CPU embedding similarity above 0.05 and deterministic source/locator tie breaks. `third_party/HELIX-LICENSE` preserves the MIT notice. The OFC keyword ranking remains the same positive-IDF BM25 baseline used in the comparison. Document diversification is an explicit evaluation function and is off in the normal hybrid path.

## Byte identity and provenance

`helix-encoder-manifest.json` pins all nine files (91,588,679 bytes) from the existing local `/operator-approved/helix-embed` directory. Its SHA-256 is:

```text
f5894d5484641a5bdf397ab921124d53554a76a9ec8ce88a393f0341c1f7c9ea
```

The manifest records each file's size and SHA-256, including the safetensors weights, tokenizer, module definitions and model card. It identifies the artifact as `helix-embed-local-tuned`, with 384 dimensions and a 256-token input limit. Long passages are still shown in full in evidence results; the encoder truncates their representation. This is a retrieval limitation, not permission to change frozen text.

At the pinned Helix commit, `docs/model_card_embed.md` describes tuning `all-MiniLM-L6-v2` on 280 pairs from fourteen notes for eight epochs / 72 steps. Its reported 0.8333 recall@5 applies to its own 24 paraphrases, not to OFC. The local checkpoint directory is **not Git tracked**. Its embedded README is the base model's card, declares Apache-2.0, and does not attest that these exact bytes came from that training run. These hashes establish the bytes used in this pilot; an artifact owner must still provide training/export provenance and confirm the model, tokenizer and dependency redistribution terms before inclusion in an offline production bundle. No model files or optional embedding dependencies are added to the OFC bundle by this change.

## Explicit enablement for disposable evaluation

Use an isolated process with the already available, reviewed local runtime. Do not modify the Helix environment or its running service. Configure all four variables; paths must be absolute:

```sh
export OFC_EVIDENCE_HYBRID=true
export OFC_EVIDENCE_ENCODER_PATH=/operator-approved/helix-embed
export OFC_EVIDENCE_ENCODER_MANIFEST=/absolute/path/to/ofc/docs/evidence-pilot/helix-encoder-manifest.json
export OFC_EVIDENCE_ENCODER_MANIFEST_SHA256=f5894d5484641a5bdf397ab921124d53554a76a9ec8ce88a393f0341c1f7c9ea
```

The adapter needs compatible `sentence-transformers`, `torch`, and `numpy` in that process. The evaluation uses the pre-existing packages inherited by Spock's Helix virtual environment read-only; it is not an approved OFC dependency lock. The checked runtime is Sentence Transformers 6.2.0, PyTorch 2.14.1+cu130 and NumPy 2.5.4. No automatic installation, download, cloud request, base-model substitution, or CUDA execution is implemented.

The loader uses CPU, two PyTorch intra-op threads, `local_files_only=True`, `trust_remote_code=False`, and safetensors-only weights. The only permitted module sequence is the checked BERT transformer, pooling and normalization sequence. Unknown files, symlinks, custom-code mappings, unsupported architecture, missing files, bad dimensions and altered bytes disable hybrid. The manifest must match the separately configured hash; replacing the manifest alone cannot authorize a different artifact. Operator-controlled model storage must remain read-only during service operation.

A hash check reads all artifact bytes on first use and after any file metadata change. Subsequent checks compare metadata (device, inode, size, mtime and ctime) and revalidate the manifest hash. Verification runs before and after retrieval. The operator hash is a local trust anchor; it does not replace provenance or licensing review.

## Isolation, cache and failure behavior

Vector records explicitly bind citation IDs to frozen passage digests. Missing vector IDs cannot shift another vector onto the wrong passage. Unknown IDs, duplicate IDs, stale passage digests, wrong dimensions, zero vectors and NaN/infinity values fail closed. Runtime encoding requires one vector per passage; a partial batch disables that search. Candidate scores convey rank only and never establish whether a claim is supported.

The cache is process-local, stores vectors and passage digests without queries or frozen text, and uses workspace, exact revision, snapshot digest, ranking version and encoder-manifest digest as its key. It holds at most four entries, each at most 5,000 vectors of 384 float32 values (30,720,000 raw vector bytes total, plus bounded Python metadata). Entries expire after 300 seconds without extending their lifetime on cache hits; expired entries are removed on the next cache/status operation and cannot be reused. A changed artifact or disabled mode clears the cache. The caller evicts a revision on a failed access/integrity recheck and checks current permissions before and after every retrieval. Restarts and restores start with no vector cache. Cached vectors never confer access.

Direct navigation's availability check does not wait behind a cold model load. Hybrid failure returns a fixed, safe reason with no model path, query or excerpt. It produces no silent keyword fallback: the UI exposes the unavailable mode and the reviewer can explicitly select keyword search. No approval, revision, citation or unsupported-claim state is written by this adapter.

For rollback, unset `OFC_EVIDENCE_HYBRID` (or set it to `false`) and restart only the disposable pilot process. Direct and keyword modes remain available without these optional dependencies. Remove the optional model mount and runtime from that process after stopping it. This does not require a database migration, source reindex, production restart or change to the protected staged release.

## Verification

`tests/test_evidence_hybrid.py` runs in the core OFC environment without Torch or Sentence Transformers. It covers disablement, missing dependencies and manifest, same-size corruption with restored mtime, missing files, pickle/extra files, symlinks, forbidden remote-code modules, missing-middle and reordered vectors, stale/duplicate/foreign vectors, invalid dimensions, nonfinite vectors, normalized ranking, deterministic RRF ties, explicit SQL-row diversification, workspace/revision/digest/ranking-version cache separation, expiry, bounded float32 storage, source-change invalidation, access eviction, and safe failure messages.

The short local smoke uses two synthetic frozen passages, a synthetic query, and denies all socket connections in its own process. It verifies successful offline CPU inference and that CUDA is not initialized. This is an encoder wiring check, not a held-out retrieval result or a substitute for the separately recorded pilot evaluation and human review.

Primary upstream references checked during this pilot: the [base model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/blob/main/README.md)
declares Apache-2.0; [Sentence Transformers' license](https://github.com/huggingface/sentence-transformers/blob/main/LICENSE)
and [PyTorch's license notices](https://github.com/pytorch/pytorch/blob/main/LICENSE)
are separate from the Helix MIT code notice. These references do not attest the
local tuned export or approve a complete redistribution package. The local offline
smoke exceeded 1 GiB RSS; enabling this runtime in the existing 1 GiB API container
is not qualified. The default bundle keeps hybrid disabled.
