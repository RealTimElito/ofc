# Follow-up release scorecard

The active follow-up is from preserved `10b0b83d6020488337407e0f56c48954f338bc65`, on `codex/backup-concurrency`. See `BACKUP_CONCURRENCY.md` for save blocking, recovery-point consistency, consecutive backup cycles and the same-host 100 GiB rehearsal. Replacement-host recovery awaits the operator's target/access. The exact final scorecard is emitted outside the sealed bundle and supersedes the earlier candidate measurements below.

**Recommendation: do not deploy.** This branch continues qualification from preserved reference `e99ef658b89ec75b5f21875a87385216251925f5`; its original tar SHA256 is `7a1a9b6546587eb2728b790fd5eaeb15eb2c46b4ef5f4d8b0156f061b664e9e0`. The reference checkout, scorecard, bundle and checksum are unchanged. `evidence/followup/reference.json` records that inventory.

This source document defines the gates and owner actions. The final **single handoff scorecard** is `release/SCORECARD-<candidate SHA>.md`, produced after testing and sealing, outside the tar so it can name the tar's own digest without a circular checksum. It records exact candidate/image IDs, measurements, bundle digest and status for every gate. The bundle's `qualification/` directory contains tests against its exact candidate images; pre-commit rehearsals under `evidence/followup/` are explicitly separate.

| Gate | Follow-up finding | Release state |
|---|---|---|
| Baseline/reference | Reference artifacts verified and preserved; separate follow-up branch | Preserved |
| Identity, input bounds, migration/jobs and publication | No application/schema change in this follow-up; rerun regression/browser/real-connector suite against final candidate | Final evidence required in bundle |
| Spock startup | Exact Snap AppArmor denial captured. Container-level NNP remains incompatible. Per-process entrypoint/probe NNP workaround boots with effective NNP=1, docker-default, seccomp and no capabilities | Diagnostic only; mandatory container-level NNP blocked |
| Network | LAN HTTPS from Spark tested; API unpublished/internal. UI ingress egress remains unfiltered, DOCKER-USER empty | Blocked on approved persistent firewall policy and final network tests |
| Image security | Refreshed base has same digest. Fresh build/rescan retains 47 high package findings (11 CVEs); Python/npm and UI reference scans clean | Failed; independent review/remediation or explicit exception required |
| Recovery | Diagnostic rehearsal restored 49 uploads / 59 referenced assets (~152 MiB) across separate disks and recovered the reference candidate; final-candidate measurements in handoff scorecard | Tested envelope only; full-volume/off-host/production-release rollback gaps remain |
| Workload | Larger fixture previously exceeded provisional burst p95 2s on `/dev/sdb1`; record every final trial, including misses | Not qualified for agreed production targets |
| Spark endpoint | Existing HTTPS route reachable and rejects anonymous requests; LAN-only supported endpoint/credential unverified | Partially verified / blocked |
| Qwen artifact | Metadata lookup reports missing GGUF blob; catalog/config alone insufficient | Blocked; no model request or substitution |
| Independent security review / real-model quality and load / UAT / release approval | Packet ready; owners/window/targets still required | Blocked; no production approval |

The accepted operator decisions now supersede every provisional target below: see `OPERATOR_DECISIONS.md`. The 100 GiB restore remains unqualified pending adequately provisioned separate backup/replacement storage and the full-volume trial. The hardcoded cap, whole-file hashing and full-tar staging limits are corrected in this follow-up; final capacity-regression evidence is required. Production NNP is mandatory; the process-level workaround cannot be accepted as its replacement.

## Remaining work by owner

- **Host/network operator:** implement the mandatory container-level NNP requirement through the separately approved Docker repair plan. Supply confirmed test-client /32s and production CIDR for TCP 443, exact model/DB destinations and maintenance window; install/reboot-test a narrowly scoped firewall only under separate authorization. Repeat strict or accepted-overlay startup, effective-process checks, permitted/denied clients and egress tests after any host change.
- **Model operator:** restore/provide the intended Qwen artifact via a separately approved change; identify the supported LAN-only URL, OFC-scoped credential and TLS trust, exact served model ID, computed GGUF checksum/quantization/provenance, llama.cpp build, GPU transformer placement/host tensors and context per active request. No listener/runner changes are authorized by this scorecard. Then one short OFC-client request, followed only in an agreed window by sustained two-generation load with Spockify activity recorded.
- **Independent security reviewer:** assess exact diff/images/SBOMs, all 47 high instances and the NNP workaround; record remediation or explicit time-limited exceptions. The packet does not grant a waiver. Reviewer identity and sign-off are outstanding.
- **Accountable owner / UAT owner:** the retention, capacity, workload and RPO/RTO decisions are supplied in `OPERATOR_DECISIONS.md`; Tim Eriksson is proposed UAT owner. Confirm UAT participants and a mutually agreed eligible Saturday window. Supply representative de-identified acceptance cases and approve report-quality criteria. Establish the first supported production release and rehearse its future rollback; approve production deployment separately.
- **Qualification implementer:** implement hold-aware retention/deletion replay, accepted backup tiers, 20 MiB/file and 100 MiB/report budgets, durable third-job queueing, and online backup architecture/scheduling compatible with the 15-minute RPO and interactive workload. These are known implementation gaps under the supplied targets. Once access and host/model prerequisites arrive, run the retest matrix below, record exact commit/environment evidence, update the scorecard and return any remaining failures. Until then, real-model load and production deployment remain unexecuted.

## Required retests for this candidate and subsequent changes

| Change | Required verification |
|---|---|
| Follow-up Compose/entrypoint/harness/bundle changes | Full Python tests including PostgreSQL/MySQL; frontend build/components/Playwright; small deployment trial; extended separate-disk restore and rollback; effective NNP/UID/caps/AppArmor/health; LAN HTTPS; image scans/SBOM; bundle checksums |
| Refreshed base/packages | All runtime tests above, backup/key/connector decryption, image/dependency scans and new image/bundle digests |
| Docker/AppArmor/NNP policy | Unmodified strict-profile reproduction or approved overlay, all processes/probes, migration/restart/restore, parser subprocesses and cleanup; security review |
| Firewall/listener change | Approved/rejected client networks, API unpublished, exact model/DB allows, arbitrary UI/API egress denial, IPv6 exposure, reboot persistence, normal HTTPS and restore |
| Qwen artifact/endpoint | Provenance, model ID, checksum/build/GPU/context evidence; one short OFC-client request; intended-model rubric; sustained two-generation trial in approved window |
| Retention/storage/targets | Representative full-volume backup/restore and measured RPO/RTO, expiration/deletion authorization and audit, disk-pressure behavior, prior-release/off-host recovery |

The implementation is reviewable; it is not qualified for the intended production environment or approved for deployment. See `SPOCK_QUALIFICATION.md`, `SECURITY_REVIEW_PACKET.md`, `RECOVERY_QUALIFICATION.md` and `SPARK_QUALIFICATION.md` for evidence and exact limits.
