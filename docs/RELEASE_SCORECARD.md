# Release scorecard

**Recommendation: do not deploy to production yet.** The hardening implementation and synthetic regression suite are delivered; the intended real model, host security profile and release approval gates remain open. No production service, database, Spockify deployment, runner or listener was changed. No cloud model was used.

The exact candidate is the checkout's `git rev-parse HEAD`; the generated offline bundle manifest records its full SHA and image IDs. `evidence/release-tests.json` identifies the source used by the repeatable test entry. Qualification of earlier source or a diagnostic security override is labeled separately. The final chat response gives the exact handoff commit.

| Gate | State | Evidence / next action |
|---|---|---|
| 0 · Reviewed baseline and disposable end-to-end flow | **Passed** | `evidence/baseline.json`, baseline commit `35f7000` |
| 1 · Identity/project isolation/legacy quarantine | **Passed for tested synthetic cases** | pytest, Playwright and migration/security fixtures; actual legacy assignment remains an operator decision |
| 2 · Input/destination bounds and connector policy | **Passed for tested synthetic cases** | Real PostgreSQL/MySQL fixtures, bounded upload tests, safe HTML and Word reader artifacts |
| 3 · Migrations/jobs/concurrent edits | **Passed for tested synthetic cases** | Populated upgrade twice, process death/lease fencing, cancellation, stale edits, capacity and idempotent publish |
| 4 · Evidence/review/publication | **Blocked on real-model qualification** | Synthetic gates pass; owner must identify/authorize the correct LAN Qwen endpoint and verify artifact/build/GPU tensors |
| 5 · Offline operations/recovery | **Blocked on host security; partial diagnostic evidence** | Docker on Spock rejects `no-new-privileges` before process start. Diagnostic runs explicitly disable it; strict production profile remains intact. Previous-release rollback and full-size RPO/RTO remain untested |
| 6 · Release qualification and decision | **Failed security gate / blocked acceptance** | API OS findings without fixes remain; independent review, coordinated real-model load and owner acceptance/go-live have not occurred |


Recorded qualification of runtime source `f3d881cc31ae80472bb199239b49f8186d7c0eb6`: **40 pytest tests passed**, including both real database engines; two component tests and the author/reviewer/admin browser workflow passed. On Spock, the short synthetic trial completed two jobs in 0.725 seconds, steady-read p95 112 ms and 20-way burst p95 1,560 ms with zero read errors. API restart took 2.2 seconds; restoration and fresh-instance acceptance took 22.312 seconds. These are small-fixture observations with the diagnostic security override, not real-model or full-size guarantees. The final bundle includes a repeat against its exact image tags in its qualification directory.

Application Python/npm audits and the web image report no known vulnerabilities. The API image scan reports **47 high, 60 medium, 69 low and 17 unknown package findings**, with no high/critical fix currently advertised for those remaining packages; this is a failed release security gate until independently assessed. No waiver is recorded.

## Required owner actions

- **Host administrator:** repair/qualify Docker's `no-new-privileges` support on Spock and execute the unmodified production-profile trial; qualify persistent firewall rules for ingress and exact model/database destinations. Current Docker is the Snap build, version 29.8.0. No daemon or host security policy was changed during this task.
- **Model operator:** identify an existing authorized LAN-only endpoint or approve a separately reviewed listener/proxy change. The read-only trace found Spockify→LiteLLM→Ollama and loopback runners; it did not verify the requested standalone service. Provide exact GGUF provenance/checksum, quantization, llama.cpp build, model ID and GPU/host tensor placement. Then permit one short OFC synthetic request and coordinate the sustained two-generation test window, recording Spockify activity.
- **Security reviewer:** independently review the final diff and remaining image advisories. Scanner completion is not acceptance of unpatched findings. Decide remediation or an explicit, time-limited exception with a rationale; no exception has been assumed here.
- **Accountable owner and reviewers:** approve workload/latency/RPO/RTO and retention targets, supply representative de-identified acceptance cases, exercise recovery/previous-release rollback, record quality outcomes, and make the separate go-live decision. Synthetic tests are not user acceptance.

The action matrix, conservative evidence-check limitations, offline installation, migration/legacy assignment, key rotation/recovery, backup schedule, cleanup and alert procedures are in the adjacent guides. Report deletion remains disabled pending the retention/purge decision. The implementation is reviewable; it is **not technically qualified for the intended production environment or approved for production**.
