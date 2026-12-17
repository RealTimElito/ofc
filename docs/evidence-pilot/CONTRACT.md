# Reviewer evidence API v1 (frozen before implementation)

Baseline OFC: `5af38e675bf3cdbe534c8995cafd30b7c1725e2e`. Helix upstream:
`58f7f9d336f70044ae9132a894445e6122db1ed8`. Both match remote main at inspection.
Protected staging bundle: `943cf0a8d108c044b0dc7c994cf809337641c6460d381a6656c25fb07949069e`.

Existing path: ReportEditorPage → EditorialPanel → current report /evidence and
/revisions → scoped ORM → snapshot_sources/check_snapshot_access. Snapshot entries
are extracted lines and captured query rows. Approval uses immutable ReportRevision.
The existing panel renders all current evidence; the pilot replaces that list with
navigation on a selected immutable revision. Existing checks and transitions remain.

GET `/api/reports/{report}/revisions/{revision}/evidence` returns metadata/body,
validation, and no candidates. Optional `citation=S3` returns that exact entry or
404 (never a ranked replacement). POST to the same URL plus `/search`, with
`{"query":"bounded claim", "mode":"keyword"}` or `hybrid`, returns at most five
candidates. Search requires the ordinary session and CSRF; any project reader may
use this read-only operation. No workspace/digest/source selectors come from clients.

Response shape: `contract_version:1`, `report_id`, `revision:{id,number,digest}`,
`snapshot_digest`, `body_md`, `validation`, `mode`, `hybrid_available`,
`unavailable_reason` (null or a generic safe reason), `candidates`.
A candidate has `citation`, `kind`, `source_id`, `locator`, `text`, `columns`,
`values`, `context` (actual adjacent entries only), `score` (null for direct).
Context entries have citation/locator/text. SQL values retain their original JSON types.
No page numbers are synthesized. Excerpts and body are untrusted plain text.

404: report/revision mismatch, absent revision or citation. 403: revoked source.
409: absent/corrupt snapshot. 413: snapshot exceeds pilot budget. 422: malformed
mode/query/citation. 429: two evidence operations already active. Hybrid unavailable
returns mode `unavailable`, empty candidates and a safe reason; never silently
substitutes keyword. The UI can explicitly select keyword after that response.

Authorization and snapshot integrity are rechecked for open/search and after ranking.
No query or excerpt is logged. Production nginx and uvicorn access logs remain off.
No live files, SQL, examples or global Helix collections are queried. Derived caches
are in-memory, bounded, revision/digest/workspace/encoder/ranker scoped and disposable.

Freeze thresholds: 100% direct resolution, zero leakage/wrong-revision/mutation;
warm search and five-editor list/open/save p95 <=1s, generation condition disclosed.
Hybrid requires >=10 percentage-point recall@5 gain and >=20% human median time
improvement without more wrong-source acceptance. Human trial >=2 people,
counterbalanced matched disjoint cases; automated measurements cannot close it.

Resource review addendum (before evaluation): all retrieval including direct/metadata
and validation shares the two-operation admission bound. Revision body <=128 KiB,
line <=8192 characters, <=32 citation starts per line and <=512 overall; oversized
inputs receive 413 without changing the existing editorial workflow.
Numeric validation additionally rejects an estimated work sum over 1,000,000
(character and numeric comparison units) to bound nested citation comparisons.
