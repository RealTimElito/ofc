# Remaining qualification for runtime 4b88169

Runtime candidate: `4b88169b4abf637dedbb62449cc496065d95d96b`. Bundle: `ofc-4b88169b4abf637dedbb62449cc496065d95d96b.tar`, SHA256 `7720eae50538134e50e654f1b0178717b60058fc1b5421a391e746cb1ea0902d`. This handoff changes documentation and gate status only. The sealed runtime bundle and its original evidence remain unchanged.

The [scorecard](RELEASE_SCORECARD.md) closes steady-state same-host backup and recovery for the measured layout and workload. [First-point admission](RECOVERY_POINT_ADMISSION.md) is required before initial writes and after repository replacement/reseed. The following gates remain open; no missing access or approval is inferred from elapsed time.

## Independent-host restore — awaiting destination and backup access

Input needed from the infrastructure/backup operators: prepared host address/name, trusted access method and authorized account, architecture/runtime, isolated restore path, usable GiB and permitted cleanup scope; how the host reaches the retained repository and obtains the outer-volume, OFC-backup and application keys through the approved secret channel. Key values must not be sent in chat. Identify any required copy/export and its source/destination paths. The original source and backup stay intact.

Plan one 100 GiB restore at a time. The measured restored allocation peaked at 100.144 GiB; reserve at least 106 GiB of usable working capacity for that destination/DB staging, plus space for runtime images/logs and any local repository copy. If staging the whole current repository locally, add at least 106 GiB for its measured 102.502 GiB footprint; retaining the full outer image needs 144 GiB instead. Actual preflight capacity must include filesystem overhead and existing data. The 106 GiB allowance alone does not cover both backup and restore. Remote backup access can avoid the extra local copy. No new same-host storage request is outstanding.

Execution once supplied:

1. Verify bundle checksum, exact API/UI IDs, host/storage isolation, key availability, clocks, permitted network paths and usable space. Record host/runtime versions. Never substitute production data for the retained synthetic fixture.
2. Select the explicit completed point and record the simulated-loss time and latest source acknowledgement boundary. Record snapshot/publication times and the point's manifest checksum. An old retained point can test restore integrity/RTO; it cannot establish a fresh <=15-minute RPO merely by resetting the clock. For a current RPO trial, repeat timestamped synthetic edits/backups on isolated Spock storage before the loss boundary.
3. Start the recovery clock before required backup acquisition/decryption. If a copy to the replacement host is necessary, include it in RTO; separately report any pre-staged prerequisite. Restore with only backup storage and keys available to the recovery process, into a new destination. Keep the original data solely as a comparison oracle outside the restored service.
4. Run full database/revision/approval/document/theme/audit/permission checks and an authorized HTTPS report open/content verification on the replacement host. Confirm project isolation, session revocation and interrupted-job reconciliation. Use exact restored paths; do not silently remount to a different runtime path. Capture actual byte/file counts and peak allocation on each volume.
5. Require <=60 minutes through usable verified service and <=15 minutes committed-data loss at the loss boundary, derived from restored records and request bounds. Report raw age at user access separately because it includes recovery duration. Record all failures/retries and retain evidence tied to the exact candidate/bundle.

A host that still needs a diagnostic process-NNP overlay cannot close production container-NNP qualification. Native strict-profile rehearsal may run on the supplied host if its operator has authorized that isolated setup; host-wide repair is a separate proposal. Re-run applicable gates if software/images/storage change. Do not copy the synthetic harness's source-database reset operations onto production.

## Five editors with the intended Qwen — awaiting verified model and window

Keep the two prerequisites independent: (1) Spock can reach a supported access-controlled LAN endpoint over trusted transport; (2) its served artifact is the requested Qwen3.8-Flash-Next-UD **UD-Q3_K_XL**, proven by actual blob/shard digests and trusted provenance. An alias/catalog entry or loopback runner proves neither. Resolve the Q3_K_M metadata discrepancy. Use the actual service URL/configuration and exact ID from authenticated `GET /v1/models`. Record serving component/build, llama.cpp build where applicable, GPU placement, any host-resident tensors, context per active slot and the OFC commit. No model substitution or cloud fallback.

With both prerequisites verified, make one short synthetic request through OFC's existing client. Credentials/CA must arrive through the approved channel. Do not alter Spockify, proxies/listeners/runners or model residency as a side effect. A necessary change must return as a separate proposal.

Only after that short request succeeds, mutually confirm a Saturday 09:00–15:00 Europe/Stockholm date, with a second window if sample counts need it. Keep Spockify serving normally, record observed traffic/residency/context/latency per condition, label no-traffic runs as idle background, and pause if the trial materially disrupts normal service.

Run the accepted workload with five authenticated editors and two simultaneous full generation jobs. Include a one-job comparison. Use the routine five-file/10 MiB input, warm model and cold style cache, 1,000–1,500-word output plus results table. Record request counts, warm-up, actual fixture bytes, endpoints, every failure and retry. Collect at least 20 completed reports **per condition**; do not discard failed attempts from reporting.

| Measure | Acceptance |
|---|---|
| List, open, save, each separately under two jobs | p95 <=1 second; acknowledged saves have durable revision/audit records |
| Submission | Job ID <=2 seconds |
| Cancellation | Visible <=2 seconds; inference slot released <=10 seconds |
| Generation, one job | p95 <=10 minutes |
| Generation, two jobs | p95 <=15 minutes per report |
| Admission/edit conflicts | Third job visibly queues; concurrent stale edit surfaces a conflict |
| Recovery under target load | Every acknowledged save/approval retained; interactive restart <=2 minutes; interrupted jobs reconciled <=5 minutes |

The known third-job waiting-queue gap and input/extraction-boundary gaps remain engineering work. Do not recast a 409 admission rejection as successful queueing or seeded storage files as upload acceptance. The backup-only save result does not close this mixed-load gate.

## Security, host/network, UAT and go-live

| Gate | Owner and required evidence |
|---|---|
| Independent security review | Organization names an application/container engineer who did not implement this candidate. Provide exact bundle, diff, SBOM/scans and `qualification/SECURITY_REVIEW_DELTA.md`. All 47 API high findings remain unresolved in the recorded database; obtain documented remediation/non-applicability or authorized time-limited exceptions, with expiry/retest conditions. Refresh scans at go-live. No self-sign-off. |
| Container-level NNP | Host operator reviews [the Docker repair proposal](DOCKER_REPAIR_PROPOSAL.md), approves any specific host change separately, and supplies a rehearsal/maintenance/rollback window. Prove strict migrate/API/UI startup, container setting and process NNP, capabilities/UID/seccomp/AppArmor, parsers/probes, restart and restore. Process NNP remains diagnostic only. |
| Firewall | Network owner supplies test-client /32s, production CIDR, approved ingress routing for TCP 443, and exact model/database destinations, ports, TLS/read-only identities. Review the concrete persistent rule plan before applying it. Test allowed and rejected clients, unpublished API, denied arbitrary egress, IPv6 and reboot persistence; no blanket flush or unapproved host change. |
| UAT | Confirm Tim Eriksson as acceptance owner, plus a representative author and a different reviewer. Agree synthetic/de-identified cases and report-quality rubric; exercise submission, evidence review, approval, export and project isolation. Record outcome against exact candidate. |
| Operational readiness | Release engineering implements/qualifies accepted retention/holds/deletion replay, backup tiers/scheduling/alerts and repository maintenance; resolves trusted UI build, input boundaries and queueing gaps. Backup custodian owns recovery-key availability and first-point admission record. File-sharing operator owns incident credential rotation. |
| Go-live | Accountable release/data owner reviews all gate evidence and exceptions, names the first supported production release and rollback/recovery basis, and explicitly approves deployment in a separate decision. A closed same-host gate is not that decision. |

The retained mapping-holder cleanup is an infrastructure action described in the original scorecard/evidence. Use only `scripts/cleanup_holders.py` and its numeric allowlist; do not force-close an unrelated namespace or repeat the credential-emitting diagnostic.

## One outstanding operator input set

1. **Recovery host and backup access:** host/account/trust, isolated paths and usable capacity, authorized setup/cleanup, repository access/copy method and protected key-delivery references.
2. **Model and window:** supported LAN URL/port, OFC-scoped credential/CA via the secret channel, exact served ID and artifact/build/GPU/context evidence; then a mutually confirmed eligible Saturday after the short request passes.
3. **Host/network owners and decisions:** named operators and rehearsal/maintenance availability for separate Docker repair approval; test-client /32s, production CIDR/443 routing, exact approved DB/model destinations and TLS/identities for the firewall proposal. Supplying these is not approval to apply host changes.
4. **Review and acceptance owners:** named independent security reviewer; confirm Tim and the author/reviewer UAT participants, acceptance cases/rubric, and the accountable go-live/rollback decision owner.
5. **Custody/incident status:** backup custodian and recovery-key access references; file-sharing operator confirmation of credential-rotation handling. Never send credential values in chat.

Retention rules, 100 GiB capacity target, performance/recovery thresholds, normal Spockify background conditions and the eligible Saturday hours are already decided and are not requested again. No production deployment is authorized by this handoff. No long-running restore or real-model test is started until its stated prerequisites are supplied and verified.
