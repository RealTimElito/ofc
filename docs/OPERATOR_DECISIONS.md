# Accepted operator decisions — 2026-12-09

These replace the earlier provisional release targets. They are requirements, not claims that the current candidate meets them. Container-level no-new-privileges is mandatory. The entrypoint workaround and every run using it remain **diagnostic**, even when effective workload NNP=1.

## Retention and deletion

| Record class | Retention target | Deletion authority |
|---|---|---|
| Sources and captured DB results | 90 days after project closure; supporting evidence retained for the approved revision's lifetime | Project owner requests; records administrator executes early deletion after dependency/hold checks |
| Drafts and superseded drafts | 90 days after publication or closure; working draft may be discarded immediately | Author/project owner discards; retention service permanently purges after expiry |
| Approved/published revisions, approvals, supporting evidence | 3 years from approval or publication, whichever is later; exact reviewed evidence preserved | Early deletion needs data-owner approval and records-administrator execution |
| Audit | 3 years from event; log deletions, approvals and policy changes | Automated expiry only; no selective deletion by application users or routine administrators |
| Encrypted backups | 15-minute recovery points for 48 hours; daily 35 days; monthly 12 months | Backup service expiry; exceptional deletion needs backup-custodian and data-owner approval |

A documented hold suspends affected expiry. Reapply deletion records after restore before reopening access. The current candidate has no hold-aware retention service or deletion ledger/replay. Do not enable the legacy age-only backup deletion option as implementation of this policy. Its hourly timer and optional days-based cleanup do not satisfy the accepted tiers or ≤15-minute RPO. Report deletion remains disabled pending implementation; this is now an implementation gap, not an unanswered policy question.

## Accepted qualification targets and current gaps

| Measure | Target | Current candidate / remaining work |
|---|---|---|
| Stored volume | 100 GiB live; 40% DOCX/themes, 30% CSV/JSON/query snapshots, 15% TXT/MD, 15% database/revisions/audit/exports; actual bytes/counts recorded | Runtime `4b88169` completes four full 100 GiB restores with bounded streaming and immutable-file reuse. Steady-state same-host gates closed for the tested layout; see `RELEASE_SCORECARD.md`. The historical 152 MiB trial remains a small-fixture pass |
| Report inputs | Routine 5 files/10 MiB; boundaries 20 MiB per file, 100 MiB per report, with extraction bounds | Current upload/proxy limit 10 MiB, text extraction 80,000 chars, project quota 100 MiB; no separately qualified 100 MiB per-report budget. These do not meet the new accepted envelope |
| Concurrency | 5 editors, 2 simultaneous generation jobs; third visibly queues; stale same-revision edit conflicts | Existing max-two admission rejects a third request (409); `stage=queued` on an admitted job is not a waiting queue. Stale-edit regression passes. Durable waiting admission and five-editor mixed-operation trial remain |
| Interactive | List/open/save p95 ≤1s under target load; job ID ≤2s; cancellation visible ≤2s and slot release ≤10s | Diagnostic read percentiles and two stub jobs are measured. Five-editor list/open/save with two intended-model jobs, submission/cancel timing remain unqualified |
| Generation | Warm intended model, cold style cache, full pipeline, 1,000–1,500 words + results table; ≥20 completions each for one job (p95≤10m) and two jobs (p95≤15m/report), all retries/failures | Blocked by missing Qwen artifact/endpoint; no substitute used |
| Process recovery | Preserve all acknowledged saves/approvals; interactive ≤2m, interrupted jobs reconciled ≤5m | Synthetic restart/revision and lease-fencing regressions exist; exact-target mixed-load acknowledgement trial remains |
| Volume-loss RPO/RTO | ≤15m committed-data loss; restore/verify usable 100 GiB service ≤60m on prepared replacement host from separate backup storage | Same-host steady-state closed: worst cycle age 314.779s; maximum full restore through user access 874.323s. Independent-host gate remains open until prepared destination and backup access are supplied |

The completed same-host trial uses live assets on `/mnt/8TB1`, a live NVMe database, and a physically independent repository in a 144 GiB ext4/LUKS image on `/mnt/8TB2`; restores use isolated NVMe space. Actual paths, device identities, byte counts and peak allocation are in `RELEASE_SCORECARD.md`. Earlier root-volume capacity evidence is historical and is not the final layout. Independent-host capacity/access is still needed as specified in `QUALIFICATION_HANDOFF.md`. Compression or sparse files must not be used to misrepresent actual recovered data volume. First-point admission must be verified before writes and again after backup storage replacement/reseed.

## Owners, window and network

Tim Eriksson is the proposed UAT owner and acceptance decision owner. A representative author and different reviewer must exercise submission, evidence, approval, export and isolation. The organization must designate an independent application/container security engineer who did not implement this candidate. No individual or independent sign-off is recorded.

Sustained-load window: the first **mutually confirmed Saturday 09:00–15:00 Europe/Stockholm** after artifact verification and one successful OFC request; reserve another if samples do not fit. No date is booked or inferred. Keep Spockify serving normally, record observed traffic/residency/context/latency; if no traffic occurs label idle background. Pause if materially disruptive. Listener/runner changes require a separate proposal.

Client ingress proposal is **TCP 443**, confirmed qualification client IPs as individual **/32** entries. The network owner must provide those addresses and the production CIDR; Spark's address is not evidence of that CIDR. The disposable random-port Spark probe is connectivity evidence only, not final-ingress qualification.

Inference destination remains proposed `data.local` (`192.168.3.106`), with URL/port/alias, scoped credential and CA/trust pending model-operator verification. Resolve the UD-Q3_K_XL label versus Q3_K_M metadata discrepancy using trusted artifact metadata and actual blob/shard digests. Record serving build, GPU transformer placement/host tensors and effective context with two active requests. External DB rules require individual destinations/ports/TLS/read-only identity from the DB owner; only isolated PostgreSQL/MySQL fixtures are authorized for disposable tests. SQLite needs filesystem controls.

The consolidated decisions above are supplied and need not be asked again. Still needed from operators: named security reviewer, confirmation of UAT participants, actual /32 clients/production CIDR, model and production DB details/secret delivery, prepared replacement host/backup capacity, approval of a concrete Docker/network repair plan, and a mutually confirmed eligible Saturday window. Implementation work on retention, budgets and queueing belongs to the implementer, not to an operator-policy ambiguity.
