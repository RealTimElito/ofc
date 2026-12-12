# Post-merge qualification disposition

## Candidate and CI

The requested source is `38138ec08cd08a1dc4a607762400668120ee0e19`.
Its tree equals the reviewed PR head `2a8087f8144b89268432fbe7f9f4609c578c56e0`.
The [post-merge push run](https://github.com/RealTimElito/ofc/actions/runs/49025056563)
completed with **failure** on 12 December 2026. Job `150795530700`, step 6
(`Run full release tests and dependency scans`), stopped at `npx playwright test`.
Ruff, 77 Python tests including disposable database connectors, the frontend build,
and two component tests passed. SQLite reported **3.55.0**. Dependency scans,
image builds and the Compose trial were configured but were not reached in this run.

The first actionable error was a 30-second timeout waiting for the Username field
at the reviewer sign-in in `frontend/e2e/publication.spec.ts`. The test clicked
Sign out and immediately called `page.goto('/')`. A click waits for the browser
action, not the asynchronous logout handler. Navigation could cancel the logout
request and reload the authenticated author's screen, where no Username field exists.
The follow-up branch `codex/postmerge-session-ci` waits for the sign-in form and
verifies an unauthenticated API response before switching roles. A deliberately
delayed first logout exercises the race. It retains the original test timeout,
publication and isolation assertions, and the full release/scan workflow.

The failed run's [evidence artifact](https://github.com/RealTimElito/ofc/actions/runs/49025056563/artifacts/16638970721)
has SHA-256 `f7ca988164b3371a526205f1d06c5f23f22bd2a88ed38c1306c402f844544f73`.
The archive was downloaded and its checksum verified. Local diagnostics and
before/after reports are in `release/postmerge-ci/`; they use synthetic accounts
and loopback services. These diagnostics are not bundle staging qualification.
The before/after summary and selected credential-free network events are committed
in `evidence/postmerge-ci-reproduction.json`. With the same 250 ms first-logout
delay, the original navigation sequence timed out at reviewer sign-in; its trace
records `net::ERR_ABORTED` for logout followed by authenticated `/api/auth/me`
responses. The fixed sequence completed the whole publication/account test in
3.0 seconds, including all four sign-outs. A separate initial cold-start attempt
timed out before reaching logout and is retained but excluded from this reproduction.

Because the requested post-merge run failed, building, sealing and staging a new
offline bundle remain pending. A successful follow-up branch run does not change
the failed result attached to `38138ec`, or silently select a different release.
Merge/release selection and production deployment remain separate decisions.

## Preserved reference

The sealed `4b88169b4abf637dedbb62449cc496065d95d96b` bundle remains unchanged:

- `release/ofc-4b88169b4abf637dedbb62449cc496065d95d96b.tar`
- SHA-256 `7720eae50538134e50e654f1b0178717b60058fc1b5421a391e746cb1ea0902d`
- Closed steady-state scorecard SHA-256
  `9f7742f9155128aa782bfd9fafb1118affc12bb8a61f4fa8cf9c6067a36d1b29`

Both hashes were checked during this follow-up. Neither the bundle nor its sealed
evidence or earlier scorecards were rewritten.

## Evidence applicability and reruns

The diff from `4b88169` to `38138ec` changes documentation, CI's host SQLite
selection/evidence upload, and the UI image's nginx pin from `1.30.8-r2` to
`1.30.9-r0`. It does **not** change backend code, migrations, backup/recovery code,
Compose security settings, frontend application code, or `docker/Dockerfile.api`.
The qualified API already built SQLite 3.55.0 privately; the CI fix makes host
tests use that same build instead of the runner's distro SQLite. It is not a new
database format or runtime SQLite upgrade relative to the sealed reference.

| Area | Evidence that still applies | Required before qualifying a new bundle |
| --- | --- | --- |
| Source-level correctness | Prior authorization, approvals, audit, revision, immutable backup and interruption regressions remain relevant to unchanged source. | Run the full release suite on the exact selected commit, including the corrected browser role transition, safe SQLite checks, real connector fixtures and dependency scans. |
| Offline installation and image identity | The old bundle's install, hashes and image findings describe only its own bytes. | Build from a clean exact checkout; record image IDs and SQLite/nginx versions; seal and hash; unpack and verify all internal checksums; load those images; install hash-locked wheels with networking disabled; migrate fresh synthetic storage. |
| nginx, HTTPS and browser behavior | Existing application assertions remain relevant; old nginx scan/startup evidence does not establish the refreshed image's behavior. | Fresh API/UI SBOMs and OS scans with scanner/database dates; TLS ingress, security headers, static assets, API proxy, login/logout, project isolation, review, approval and export checks against the loaded bundle on isolated Spock staging. |
| Backup consistency and save durability | The closed 4b same-host result remains valid for its recorded images, storage and limits: 13,126 acknowledged saves, zero failures, all audits durable, p95 83.143 ms; interrupted-copy restore passed. | Compare the rebuilt API's packages/runtime with the sealed reference. Re-run consistency/durability smoke on the new bundle. Repeat five-editor backup cycles if runtime/storage/limits differ or to claim new-candidate numerical qualification; do not relabel old measurements. |
| Recovery timing | 4b's 100 GiB same-host result remains a scoped historical pass: worst cycle RPO 314.779205 s; worst verified HTTPS-open RTO 874.323145 s. | A new candidate's end-to-end RTO includes its refreshed nginx startup and user verification. Repeat the timed restore before claiming a new-candidate 100 GiB RTO; measure recovery-point age from restored commits. Separate replacement-host qualification remains open until target/access is supplied. |
| First recovery point | The operator admission procedure and storage layout evidence remain applicable. | Apply `RECOVERY_POINT_ADMISSION.md` to the actual repository, including after replacement/reseeding. Verify a completed point by independent restore before admitting writes; a historical seed verification does not transfer. |
| Security and environment | Diagnostic process NNP results and host failure analysis remain evidence, not production approval. | Independent security review, mandatory container-level NNP on Spock, firewall qualification, UAT and go-live approval remain open. No host-wide changes are authorized by this follow-up. |
| Mixed real-model load | No previous synthetic run qualifies Qwen. | Verified trusted LAN endpoint, exact intended Qwen artifact/build/GPU/context evidence and agreed test window; then five editors with two real jobs, plus the required sample counts. |

The operator decisions and outstanding environments remain in
`QUALIFICATION_HANDOFF.md`. Production is not deployed or approved by this work.
