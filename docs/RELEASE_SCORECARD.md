# OFC release scorecard — 4b88169b4abf637dedbb62449cc496065d95d96b

## Gate closure recorded on 2026-12-12

**Steady-state same-host backup and recovery: CLOSED — PASS**, as requested by the operator, for the exact tested configuration below. **Production deployment remains unapproved.** Initial seeding, backup-storage replacement/reseed, independent-host recovery and real-Qwen mixed-load acceptance are not covered by this closure.

Tested runtime commit: `4b88169b4abf637dedbb62449cc496065d95d96b`. Preserved bundle: `ofc-4b88169b4abf637dedbb62449cc496065d95d96b.tar` (544,542,720 bytes), SHA256 **`7720eae50538134e50e654f1b0178717b60058fc1b5421a391e746cb1ea0902d`**. This documentation follow-up does not rebuild or reseal it. The original bundle, original scorecard SHA256 `87c0074b516dfb4a7f114f3479474191e7d0ce43dd125e5cc10411fbcd2ae0a5`, and original evidence remain preserved. A revised detached scorecard records this closure separately. Documentation commits are not newly tested runtime candidates.

| Gate | Decision and qualifying evidence |
|---|---|
| Steady-state backup under five-editor saves | **CLOSED — PASS.** Matched 20.504 GiB p95 72.381 ms, maximum 193.381 ms, zero failed saves; 1,585/1,585 acknowledgements durably verified. At 100 GiB, 13,126/13,126 saves durably verified, zero failures, overall p95 83.143 ms; highest per-backup-cycle p95 581.881 ms. |
| Steady-state same-host recovery/RPO | **CLOSED — PASS.** Four full 100 GiB point restores from physically independent backup storage. Worst cycle recovery-point age 314.779 seconds (<=900); maximum restore through verified HTTPS report access 874.323 seconds (<=3,600). Interrupted mid-copy backup preserved the preceding point, which restored successfully. |
| First completed verified point | **REQUIRED before admitting writes**, initially and after storage replacement/reseed. The first seed took 1,860.751 seconds with no completed point until publication. Follow [the admission procedure](RECOVERY_POINT_ADMISSION.md); record a full restore and boundary consistency before enabling writes. This is an operator procedure, not an implemented automatic interlock. |
| Independent-host recovery | **OPEN.** Awaiting the prepared destination, authorized access, capacity and backup/key access. Same-host closure does not satisfy this gate. |
| Five editors / two intended Qwen jobs | **OPEN.** Awaiting trusted LAN endpoint, verified intended artifact, successful short OFC-client request and mutually confirmed window. |
| Independent security / container-level NNP / firewall / UAT / go-live | **OPEN.** Separate reviews, environment evidence and approvals remain required; 47 high API-image findings are unresolved in the recorded scan. |

### Tested layout and maintenance limits

| Role | Exact tested placement or limit |
|---|---|
| Live immutable assets | `/mnt/8TB1/tim/ofc-backup-trials/20261212-separated/100g/live`, first 8 TB HDD `/dev/sdb1`, device 8:17 |
| Live database / WAL / SHM | `/mnt/1TB2/ofc-reuse-20261212/separated-db100`, NVMe `/dev/nvme2n1p1`, device 259:12; nested at `/data/db` |
| Independent repository | `/mnt/8TB1/tim/ofc-backup-trials/restore-volume-20261212/independent-vault/repository`; ext4/LUKS mapper 252:0 backed by `/mnt/8TB2/ofc-recovery-qualification-20261212/restore-target.luks` on second 8 TB HDD `/dev/sda1`, device 8:1; 144 GiB reservation |
| Disposable restore | `/mnt/1TB2/ofc-reuse-20261212/separated-restore`; one point at a time, original source retained as a comparison oracle; same host, no physical disk erased |
| Backup worker | **Separate container/cgroup**, 1 GiB memory, 1 GiB memory-plus-swap (no additional swap), 2 CPUs, 128 PIDs, 256 MiB private tmpfs; no network; UID/GID 10001, read-only root, capabilities dropped |
| Serving API | Separate 1 GiB memory / 2 CPU allocation; SQLite FULL durability and durable audit acknowledgements retained |
| FD limits / security qualification | Worker starts at soft/hard 1024/524288; it temporarily raises its own soft limit. Process NNP diagnostic only; mandatory container-level NNP remains open |
| Steady-state cadence | Four points, minimum 300-second selected-snapshot spacing; includes interrupted-copy/retry. Reuse cycles 9.298–9.548 seconds; source workload and small per-cycle sample counts are reported below |
| Sampled storage peaks | Live HDD 100.526 GiB; DB/staging NVMe 1.874 GiB; repository inner allocation 102.502 GiB; restore 100.144 GiB; combined NVMe peak 101.386 GiB. Inner repository blocks are contained in, not added to, the 144 GiB backing reservation |

Evidence is inside the unchanged bundle's `qualification/`: `separated-100g.json` and its edit/trace/storage ledgers, `fresh-20g.json`, `reference.json`, `qualification-summary.json`, `separated-storage-topology.json`, `repository-inventory.json`, `storage-summary.json`, `separated-effective-security.json`, `recovery-timeline.csv`, and `fresh-checks/release-tests.json`. The separate closure record hashes the principal evidence files. Earlier `fresh-100g` software-only results are explicitly superseded by `separated-100g` for storage independence.

The [remaining qualification handoff](QUALIFICATION_HANDOFF.md) defines execution once prerequisites arrive and contains one consolidated operator input set. Accepted retention/volume/latency decisions remain unchanged. Production scheduling/alerts, retention/holds/deletion replay, repository maintenance and other engineering gaps are carried forward; closing measured steady-state gates does not mark those implementations complete.

## Preserved measurement detail

**Not approved for production deployment.** Tested candidate `4b88169b4abf637dedbb62449cc496065d95d96b`, branch `codex/backup-reuse`. Reference `30b705702ee69919f4c8c29b33c5053d6ebd4f9a`, bundle SHA256 `410e10ff9c698e7b9a78f3ce33fb65cf97cb9a6cf4d22ac0ce2fc9ac34b6f843` and external scorecard SHA256 `5863bde4bb758f473dab1e53e1fb595189866d98046a7853c5c3061219248c1d` are preserved. No production deployment, credential rotation, host Docker/firewall repair or Spockify/runner/listener change occurred.

API image configuration digest `sha256:9f2a34fb47c84368ea437bc8fb67d92c97132736d64d5531f39e7d0be0cbc37e`. UI image configuration digest `sha256:a096b6633dd38aa683fa8f6b06739ced41a961c2eb7c15619f3aef40dda1fd36` is explicitly reused from `10b0b83d6020488337407e0f56c48954f338bc65`; UI sources/configuration are unchanged. These are local image IDs, not registry manifest digests. The original bundled scorecard predates this closure; the checksum and closure decision above identify the preserved runtime artifact.

## Cleanup diagnostic

PASS: three regression tests on this commit insert a random synthetic credential into process metadata, mount options/source, a bind alias, malformed arguments and error paths. Both stdout and stderr exclude the value. The helper also works with cmdline/environ/comm replaced by directories, proving it does not depend on reading them. Only numeric device/PID/namespace/mount IDs and a read-only flag are emitted. The former broad command-line diagnostic is retired. File-sharing credential rotation remains the service operator's responsibility; no credentials were rotated.

## Matched five-editor saves during backup

Fixture: 22,016,237,611 bytes (20.504 GiB), 1,282 files, 1,280 × 16 MiB binary theme assets, 8,192 Markdown database documents and one referenced TXT. Retained immutable file bytes are hardlinked into isolated fixtures; database/control files are independent copies. Both runs use the same seed, five separate authenticated sessions/reports, about 1,200 words per report, two excluded warm-up saves per editor, one-second think time, and 10 seconds before/after backup. Endpoint `PATCH /api/reports/{own_report_id}`; GET only after errors. No generation active. Counts differ because this is a closed-loop workload over the backup duration. Loopback HTTP and process-level NNP are diagnostic conditions.

The reference DB and bulk assets shared an HDD and the API's 1 GiB / 2 CPU cgroup. The smallest measured correction places SQLite/WAL/SHM on a dedicated NVMe bind and runs backup in a separate bounded 1 GiB / 2 CPU maintenance container. API limits and durability are unchanged. Production Compose requires `OFC_DATABASE_STORAGE`; deploying/migrating existing data needs a separately approved offline procedure. No production DB was moved. No schema migration is required. The matched run keeps the existing single-file backup format, separating serving-resource changes from the new repository format.

| Condition | Backup-active saves | p95 ms | Longest ms | Failed saves | All acknowledgements durably verified |
|---|---:|---:|---:|---:|---:|
| reference_hdd_shared | 850 | 1916.467 | 4504.931 | 0 | 936/936 |
| intermediate_nvme_shared | 1227 | 2016.718 | 2141.236 | 0 | 1326/1326 |
| candidate_nvme_isolated | 1485 | 72.381 | 193.381 | 0 | 1585/1585 |

| Measured stage, p95 per save | Reference ms | Candidate ms |
|---|---:|---:|
| Synchronous handler admission | 1.138 | 1.269 |
| Async thread admission | 0.830 | 1.130 |
| Application writer admission | 794.110 | 26.535 |
| Database commit | 349.524 | 6.828 |
| Durable HTTP-audit caller wait | 1092.109 | 34.198 |
| Shared audit database commit | 270.140 | 1.290 |

PASS for this backup-only save workload: p95 **72.381 ms**, longest **193.381 ms**, **0 failed saves**; all **1585** acknowledgements have immutable revisions, matching digests, transactional revision audits and durable HTTP audits after forced process restart. Small-fixture backup 311.448s; restored and opened through an author API session.

The phases overlap; their percentiles must not be added. HDD sync/commit latency and serialized writer waits dominated the reference. NVMe alone reduced typical commit time but the shared cgroup repeatedly reached its memory limit and retained approximately two-second stalls. Separate maintenance removed those API memory-limit events in the matched runs. API I/O pressure fell from 25.816% to 0.039%. Physically read HDD bytes during the measured backup intervals: reference 22,096,674,816; candidate 22,017,273,856. Host disk counters include unrelated services. Timing-only intermediate syscall traces were not attached during the final comparison. See `SAVE_DIAGNOSIS.md`, client ledgers, joined traces and raw cgroup/disk counters.

The five-editor/two-real-Qwen-job p95 gate remains OPEN; list/open/save under two real jobs, submission/cancellation and generation latency are not established by this save-only run.

## Why the earlier 100 GiB RPO was 28.35 minutes

The preserved reference fixed its database snapshot before copying/encrypting every asset, then reread the entire archive for its final checksum. Its command lasted 1,668.154s; another 32.445s elapsed before simulated loss. The actual newest restored revision's request bounds give 1,700.850s (28.35 minutes) at loss. The archive was atomically published/fsynced before that checksum reread, but the reference did not log the exact publication instant, so no earlier availability timestamp is invented.

The first repository implementation reduced unchanged-asset cycles to 2.4–4.4s, but its first 100 GiB seed still published a 976.6-second-old snapshot. This failed result is retained; its superseded full restore was deliberately stopped. The final candidate refreshes any capture older than 300s before publication, reusing already durable immutable objects while recapturing both the database and current asset inventory consistently. Three failed freshness attempts preserve the previous point and fail closed. No stale point is silently labelled current. Initial seeding remains unprotected until the first completed point exists. In the final separate-drive run this seed operation took 1,860.751s (31.013 minutes); the selected fresh snapshot was only 8.925s old at independent publication.

## Final 100 GiB recovery-point trial

Seed dataset: **107,374,182,400 bytes**, **6,369 files**, **11,679 documents**. Physically allocated synthetic assets; no sparse-data shortcut. Mix by bytes: 40% valid DOCX/theme assets (2,560 assets), 30% CSV/JSON (1,920), 15% TXT/Markdown (960), and 15% application SQLite plus retained exports (928 asset files plus DB). Initial DB 542,535,680 bytes. Actual point byte/file counts and extension mix are in `repository-inventory.json`; DB growth under edits and the interruption's new 16 MiB theme are included. These seeded storage fixtures do not qualify upload/extracted-content limits or the 100 MiB report boundary.

Live assets are on Spock `/dev/sdb1` (`/mnt/8TB1`), and the live DB is on `/dev/nvme2n1p1` (`/mnt/1TB2`). The independent encrypted repository is inside the existing 144 GiB ext4/LUKS2 backing image on `/dev/sda1` (`/mnt/8TB2`), physically separate from both live devices. Restores use an isolated NVMe directory. The original source DB remains on that NVMe as a consistency oracle; no physical disk is erased or replaced. `separated-storage-topology.json` verifies the mapper backing file and device identities. exFAT/physical drives were not formatted. The prior fixture and reference backups remain intact. This is a **same-host disk-loss rehearsal**, not replacement-host recovery.

An earlier 4b trial (`fresh-100g`) passed software/timing checks but co-located the live DB and vault on NVMe; it does not qualify loss of the database device. Its evidence is preserved as the first layout. The final trial is `separated-100g`.

Four completed points were taken with five editors saving continuously and a minimum 300-second selected-snapshot interval. Before point 2, an extra backup was SIGKILLed after writing part of a new object's ciphertext. CURRENT remained at point 1. Every completed point, including that preceding interrupted point, was subsequently restored in full from the separate encrypted repository, without relying on earlier point manifests, and opened through a fresh HTTPS API/UI mounting only restored storage.

| Point | Selected snapshot (Europe/Stockholm) | First independently restorable | Backup operation s | Assets copied / reused | Age at publication, upper s | Prior available point age before this publication, upper s |
|---|---|---|---:|---:|---:|---:|
| 1: `1006ec52901a445082b5f3c60a1110d0` | 2026-12-12T14:06:03.790+01:00 | 2026-12-12T14:06:11.805+01:00 | 1860.751 | 6368 / 0 | 8.925 | Initial seed |
| 2: `a8dc60845db848ad8c4597a9cc2ee704` | 2026-12-12T14:11:08.151+01:00 | 2026-12-12T14:11:17.621+01:00 | 9.548 | 1 / 6368 | 9.650 | 314.742 |
| 3: `8b58d33ae18c421d8a3fbfb3a291362d` | 2026-12-12T14:16:08.908+01:00 | 2026-12-12T14:16:18.247+01:00 | 9.404 | 0 / 6369 | 10.269 | 310.275 |
| 4: `f867faf2414b4dff802e9fc82380c128` | 2026-12-12T14:21:09.625+01:00 | 2026-12-12T14:21:18.847+01:00 | 9.298 | 0 / 6369 | 10.068 | 310.869 |

All capture attempts, including superseded initial snapshots, are retained in the authenticated manifests and `qualification-summary.json`:

| Point / capture | Snapshot epoch | Copy completed epoch | Elapsed s | Published capture |
|---|---:|---:|---:|---|
| 1 / 1 | 1797078911.139495 | 1797080763.767260 | 1852.628 | False |
| 1 / 2 | 1797080763.790969 | 1797080771.703922 | 7.913 | True |
| 2 / 1 | 1797081068.151069 | 1797081077.543597 | 9.393 | True |
| 3 / 1 | 1797081368.908846 | 1797081378.159224 | 9.250 | True |
| 4 / 1 | 1797081669.625590 | 1797081678.743336 | 9.118 | True |

Actual authenticated point inventory:

| Point | Plaintext bytes | Files | Database bytes |
|---|---:|---:|---:|
| 1 | 107,466,424,320 | 6,369 | 634,777,600 |
| 2 | 107,498,213,376 | 6,370 | 649,789,440 |
| 3 | 107,513,008,128 | 6,370 | 664,584,192 |
| 4 | 107,527,806,976 | 6,370 | 679,383,040 |

Per-cycle save latency during backup (small reuse cycles have small sample counts):

| Point | Saves | p95 ms | Longest ms | Failures |
|---|---:|---:|---:|---:|
| 1 | 8765 | 82.933 | 563.584 | 0 |
| 2 | 46 | 178.512 | 179.082 | 0 |
| 3 | 45 | 581.881 | 582.115 | 0 |
| 4 | 45 | 480.168 | 480.675 | 0 |

Worst measured consecutive-cycle recovery-point age, including interruption/retry: **314.779s (5.246 minutes)** — PASS against 900s. This uses the newest timestamped revision actually present in each restored database and its recorded request start/response bounds; it is not inferred from archive mtime or scheduling interval. The upper bound uses request start and, for the overall worst case, the slightly later durable CURRENT selection. First independent publication and each prior-point age are reported separately. An empty repository has no recovery point during initial seeding. These observations qualify this fixture/cadence, not arbitrarily large change rates or the inherited hourly timer.

Full-trial saves: **13126**, failures **0**, overall p95 **83.143 ms**, longest **582.115 ms**. All **13126** acknowledgements were verified after forced restart. Individual backup-active distributions remain in the raw trial JSON; short reuse cycles have small sample counts.

| Restored point | Newest recovered report / revision | Recovered acknowledged edits | Restore through verified user access, s |
|---|---|---:|---:|
| 1 | Report 3, revision 8795 (number 1759) | 8780 | 874.323 |
| 2 | Report 5, revision 10225 (number 2046) | 10210 | 867.584 |
| 3 | Report 2, revision 11636 (number 2327) | 11621 | 866.563 |
| 4 | Report 4, revision 13046 (number 2610) | 13031 | 863.645 |

Maximum same-host RTO through user access: **874.323s (14.572 minutes)** — PASS against 60 minutes for this rehearsal. RTO includes authenticated decrypt/hash checks, SQLite/FK and revision/audit/file/permission verification, new service startup, author login and restored report body verification over HTTPS. The latest restored point loses at most **20.640s** of committed edits at the end of the load run. Older deliberately selected points have larger end-of-run loss intervals; those are not the worst age of the latest available point during the backup cycle. The source fixture remained an independent consistency oracle. No physical disk was erased. Age at user access includes recovery time and is distinct from RPO at loss; both are retained in `separated-100g.json`.

Every restored current-report pointer and immutable revision digest agrees. Referenced documents/themes exist, bytes authenticate/hash correctly, owner-only permissions hold, sessions are revoked, and recovered audit rows form the complete prefix from the source database. Pre-boundary acknowledgements are present and post-boundary requests are excluded. Captured committed-but-not-yet-acknowledged edits are identified separately. `synchronous=FULL` and durable audit acknowledgements remain enabled.

Sampled peak allocated trial-file blocks, every two seconds (unique inodes, publication hard links not double-counted):

| Container path | Peak bytes | Peak GiB |
|---|---:|---:|
| /data | 108,861,493,248 | 101.385 |
| /backup | 110,060,634,112 | 102.502 |
| /trial | 547,196,928 | 0.510 |
| /restore | 107,528,486,912 | 100.144 |

Per-volume trial allocation, sampled every five seconds:

| Volume / trial group | Peak bytes | Peak GiB |
|---|---:|---:|
| live_hdd | 107,938,648,064 | 100.526 |
| live_database_nvme | 2,012,585,984 | 1.874 |
| backup_inner_second_hdd | 110,060,634,112 | 102.502 |
| restore_nvme | 107,528,486,912 | 100.144 |

The live HDD group includes source/control seeds; immutable asset inodes are shared with preserved fixtures. NVMe groups separate active DB/WAL/temporary snapshots from the disposable restore. The backup repository is inside the reserved 144 GiB image on the second HDD; do not add inner blocks to that physical reservation. Sampling can miss shorter transient peaks. For this fixture/four points reserve at least 101 GiB live/control on the first HDD, 106 GiB NVMe working capacity for DB/staging and one restore, and the 144 GiB backup backing image on the second HDD. Earlier retained evidence and production retention tiers are additional. The sampled combined NVMe peak was 101.386 GiB. See `storage-summary.json` and `STORAGE_TOPOLOGY.md`, including the requirement to align restore destination and service runtime paths.

The backup backing file reserves **144 GiB** on the second drive regardless of inner allocated-file usage. `/data/db` is a nested NVMe mount; database snapshots/WAL belong to the NVMe budget, while immutable `/data` assets are on the first HDD. `storage-before.json` and the final storage ledger separate host volumes; host-wide totals include unrelated data. Repository inventory: **6374** encrypted objects, **110,022,544,126** ciphertext bytes. Superseded DB objects and interrupted private staging may remain; no retention/GC was run. One full restore at a time avoids doubling destination capacity. No additional storage is needed for this rehearsal; production retention tiers need separate capacity planning.

The disposable backup-repository filesystem was unmounted normally. The encryption mapping remains open because a private mount namespace still holds it; only the allowlisted numeric holder diagnostic was used. No unrelated process or service was changed. The infrastructure operator may close the mapping once the holder releases it; details are in `storage-cleanup.json` and `final-safe-mount-holders.json`.

## Release and security checks

77 Python tests passed, including repository/operations/cleanup regressions and isolated PostgreSQL/MySQL connectors; frontend build/component tests, Playwright workflow, dependency audits, disconnected hash-locked wheel installation/migration/repository restore and diagnostic Compose checks passed on this exact commit. No schema change. Earlier 152 MiB recovery remains a small-fixture pass. Independent security sign-off and production-release rollback qualification are not claimed.

Trivy 0.77.0, database updated 2026-12-11 19:05:46 UTC: API **0 critical / 47 high / 61 medium / 69 low / 17 unknown**; UI **6 medium**, zero high/critical. All 47 high findings remain unresolved, with no fixed Debian version advertised by this database. Before/after image IDs, affected packages/installed versions, fix/status/advisory fields, raw scans and SBOMs are in `fresh-image-scans/`. Private SQLite 3.55.0 is used at runtime; installed distro-library findings remain visible for review. The inherited UI rebuild/package-pin issue remains open; no downgraded nginx was substituted. See `SECURITY_REVIEW_DELTA.md`.

The new repository uses independent HKDF-derived keys and authenticated immutable objects, a complete encrypted manifest per point, durable atomic publication and CURRENT replacement. Restore authenticates and hashes every object. Shared-object loss can damage multiple points; regular complete restores/scrubs and separate replicated storage remain necessary. Metadata matching is only a local reuse optimization. No automatic retention deletion, object GC, hold enforcement or deletion replay has been added.

Container-level no-new-privileges remains mandatory. The Snap Docker/AppArmor startup failure and smallest repair proposal remain in `docs/DOCKER_REPAIR_PROPOSAL.md`; process-level NNP measurements are diagnostic only. Docker repair and firewall application still require separate approval.

## Remaining items by owner

| Owner | Remaining action / gate |
|---|---|
| OFC / release engineering | Implement accepted retention/holds/deletion replay and backup tiers, scheduling, failed/stale-point alerting, repository scrub/replication/GC policy. Qualify upload/extraction boundaries, visible third-job queue and full interrupted-job/load behavior. Restore a trusted UI build and remediate advertised nginx fixes. Apply the storage/maintenance deployment procedure only in its separately approved window. |
| File-sharing service operator | Rotate credentials exposed by the previous broad cleanup diagnostic. No rotation was performed here. |
| Infrastructure operator | Supply prepared replacement host and access when ready; replacement-host recovery remains OPEN. Review/approve Docker/container-NNP repair separately. Confirm production storage protection and retention-tier capacity; trial storage is available. |
| Network/database owners | Supply confirmed test-client /32s and production CIDR, exact approved DB/model destinations, TLS/read-only identities; approve/test firewall policy separately. |
| Model operator | Supply trusted LAN-only endpoint, OFC-scoped credential/CA and exact served model ID; verify intended Qwen3.8-Flash-Next-UD UD-Q3_K_XL blob/shard digests and provenance; resolve Q3_K_M metadata discrepancy/missing artifact. Record serving build, GPU/host tensors and effective two-slot context. No real-model request, substitution or cloud fallback occurred. |
| Independent security reviewer | Organization must name an engineer who did not implement the candidate. Review the 47 high findings, authorization/secrets, repository crypto/publication/reuse assumptions, mandatory NNP and firewall evidence. Sign-off remains OPEN. |
| Tim / UAT representatives | Confirm Tim Eriksson as UAT owner and representative author/different reviewer. After endpoint/artifact verification and a short OFC request, mutually confirm a Saturday 09:00–15:00 Europe/Stockholm load window with Spockify serving normally. Five-editor/two-Qwen-job performance and human acceptance remain OPEN. |

Retention, volume and latency/RPO/RTO decisions already supplied are preserved and are not requested again. No additional input was needed for these isolated trials. Deferred inputs are replacement-host access, trusted model provenance/access, network/database destinations, named independent reviewer, UAT confirmation and then the load window. Docker repair, firewall application and production deployment require their separate approvals.

## Required reruns after changes

Backend, SQLite, image or backup/restore changes: rerun unit/integration and dependency/image checks, matched five-editor backup/save profiling, forced-restart audit verification, interruption/point-consistency tests and consecutive-cycle full 100 GiB RPO/RTO on the resulting exact commit. Storage/resource/cadence changes require repeated measured trials. UI remediation requires rebuild/rescan, browser/security/HTTPS restore checks and resealing; repeat timed recovery if startup behavior changes. Run replacement-host and real-model gates only after their prerequisites exist. Evidence-only updates must keep the tested runtime commit explicit.
