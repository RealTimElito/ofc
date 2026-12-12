# First recovery point: operator write-admission procedure

Applies to tested runtime `4b88169b4abf637dedbb62449cc496065d95d96b`. This is an operator procedure, not an automatic application interlock. Closing the steady-state same-host gates does not authorize production deployment. Container-level NNP, firewall, independent review, UAT and go-live approval remain separate requirements. See [the scorecard](RELEASE_SCORECARD.md).

Run this procedure before initial production writes, after replacing/reformatting/reseeding backup storage, after losing the only verified repository, or after changing its keys or location such that the existing verification no longer applies. A copied `CURRENT` file, old verification record, successful backup command or mounted disk alone is insufficient. A replacement repository must be verified at its new location using the keys actually available to recovery operators.

## 1. Hold writers and establish the recovery baseline

The release operator owns the admission decision; the backup custodian supplies repository access and protected keys. Keep the approved ingress closed to application users. Drain and stop OFC API/worker writers, generation jobs, scheduled imports and other OFC mutation paths before seeding. An ingress restriction alone does not stop background writes. Do not stop unrelated host services. This candidate has no general read-only switch: use the deployment's approved service controls and verify that no OFC writer remains active. Leave writes blocked on any uncertainty.

For a replacement repository, record the final acknowledged report revision IDs, body digests and durable audit event/correlation IDs before stopping writers. Preserve the old repository and its keys where available; do not delete or overwrite it to make room. For a new installation, use a controlled synthetic acceptance report and known identities/roles, or record the bootstrapped empty state. Do not admit ordinary production users to create the baseline.

Record a unique admission-run ID, local time with offset, candidate and image IDs, bundle checksum, source/backup/verification device identities, exact dataset bytes/file counts, last acknowledged commit bounds, and the time writers became quiescent. Treat keys, application credentials and decrypted data as confidential; put only key identifiers and access references in the evidence.

## 2. Confirm storage and maintenance isolation

Use the qualified placement: live immutable assets on one device, SQLite/WAL/SHM together on durable NVMe, and the backup repository on a device independent of **both** live volumes. Use a fresh verification destination with adequate space and no mount of live application data in the verification service. POSIX permissions, fsync and atomic publication must work. The tested 100 GiB rehearsal used a 144 GiB ext4/LUKS image on the second 8 TB HDD for the repository; the physical drive was not formatted. Device names are evidence, not portable deployment identifiers.

Run backup in its own maintenance container, not `docker exec` inside the serving API. Match its tested 1 GiB memory limit, 1 GiB memory-plus-swap limit (no additional swap), 2 CPU limit, 128 PID limit, UID/GID 10001, read-only root, all capabilities dropped, and 256 MiB private `/tmp`. Deny maintenance networking. The API has its own separate 1 GiB / 2 CPU allocation. Provide the same asset and nested database mounts to backup, a writable repository, and owner-only read-only key mounts. Verify the file-descriptor hard limit supports the asset inventory; the test used soft/hard 1024/524288 and the process raised its own soft limit temporarily.

Production requires container-level `no-new-privileges:true`. The measured Spock runs used process NNP only and do not satisfy that requirement. Do not copy their diagnostic entrypoint override into production. Follow the separately approved Docker repair plan before starting the production profile. Record selected effective container limits/security fields; never dump full process arguments, environments or unrestricted container inspection output.

## 3. Publish one point and pin its identity

Inside the approved maintenance container, with live assets at `/data`, the actual live database at `/data/db`, the independent repository at `/backup/repository` and protected key at `/run/secrets/backup-key`, run:

```sh
OFC_DATA_DIR=/data python -m app.backup_repository backup /backup/repository \
  --key-file /run/secrets/backup-key --refresh-after-seconds 300
```

Save the JSON result and exit status to protected evidence. Require success, a valid `point`, all capture timestamps, `independently_restorable_epoch` and `current_published_epoch`. Read only the point ID from `CURRENT` and require that it matches the returned ID. Record the encrypted manifest checksum. These checks establish completed publication, **not yet a verified restore**. Pin that exact point for verification; do not accidentally restore a newer `CURRENT`. Serialize or pause this repository's scheduled publishers during initial verification, without deleting any points.

The first 100 GiB seed took 1,860.751 seconds in the tested layout. Its old capture was superseded before publication. Until a completed point exists, an empty repository protects no writes. A slow or failed seed must never be treated as a successful steady-state cycle.

## 4. Restore and verify that exact point

In a separate restricted verification container, mount the repository read-only, mount the protected key read-only, and mount only a fresh destination parent at `/verify`. Do not mount live assets or the live database. Substitute the recorded 32-character point ID below; `/verify/data` must not already exist:

```sh
python -m app.backup_repository restore /backup/repository \
  --point "$OFC_VERIFIED_POINT_ID" --destination /verify/data \
  --key-file /run/secrets/backup-key \
  --max-bytes 137438953472 --max-files 100000
```

The 128 GiB/100,000-file bounds cover the tested fixture, not arbitrary future growth. Requalify larger budgets. Require exit zero, the matching returned point/snapshot, full authenticated object and hash verification, and SQLite integrity/foreign-key success. The command authenticates every referenced object; it does not rely on the live source to fill gaps. Missing/corrupt objects or unavailable keys keep admission blocked. The old point remains available if a new backup is interrupted.

Start the matching API/UI images against **only** the recovered data and separately supplied application keys. Repository restore rewrites stored paths to `--destination`: for this example the isolated API must use `OFC_DATA_DIR=/verify/data` and mount the recovered directory there. It cannot simply be remounted as `/data`. An eventual production restore must align its destination and runtime path in the approved deployment plan. The legacy archive's `--runtime-root` option is not a repository-restore option.

Before allowing even test-user access, apply approved deletion records and holds to a restored production dataset. The candidate does not implement automated deletion replay; absence of a required replay procedure blocks reopening. Synthetic qualification has no historical purges to replay.

Verify and record:

- Every recorded pre-freeze acknowledgement has its immutable revision, matching digest and durable audit event; current report pointers agree with those revisions. Record the newest recovered commit ID and its request/commit time bounds, not just archive mtime.
- Approved revision content, approval/reviewer links and supporting evidence are unchanged. Compare the original audit-history prefix; new verification logins may append events.
- All referenced documents, themes and exports exist with matching bytes/hashes. Files are owned by the intended UID with owner-only permissions; browser sessions are revoked and interrupted jobs are reconciled.
- An authorized author can log in over trusted HTTPS, open the selected restored report and verify its content; an unrelated project user is denied. A reviewer can inspect the approved revision/evidence/export. Test connector decryption only against approved isolated destinations.
- Record restore start, full verification completion, user-open completion, RTO, newest recovered commit bounds, and recovery-point age. Record any intentionally excluded post-snapshot edits separately. Do not equate time spent verifying a frozen source with lost committed writes.

The reusable trial checks are in `scripts/backup_boundary_worker.py`, `scripts/backup_concurrency_trial.py` and `scripts/restored_service_check.py`. They demonstrate the synthetic checks; their diagnostic NNP setup is not a production deployment recipe.

## 5. Sign the admission record, then enable approved operation

The operator and backup custodian record **VERIFIED** only when the explicit point restores from the intended repository with all checks above passing and covers every durable live commit at the quiescent boundary. Confirm that the live source has stayed quiescent throughout and that `CURRENT` still names the verified point. If either changed, reconcile and repeat verification for the new boundary/point before admission. Store the record outside the live volume and link it to the point/manifest and evidence checksums. A verification record from a former disk or repository generation does not carry over automatically.

The record must contain: operator/custodian identities; candidate/image/bundle IDs; repository location/device/generation and point/manifest checksum; protected key references; source freeze and newest recovered commit bounds; snapshot/publication/verification times; all check results; restore/user-open timing; measured capacities; and the planned cadence/alert owner. Failure or missing evidence means **BLOCKED**, with writers still stopped.

Before admitting writes, the separate go-live owner must also have accepted the remaining release gates and approved the deployment. Enable the qualified backup operation immediately on admission and then at the tested cadence (300-second selected-snapshot spacing), with monitored publication/failure/recovery-point-age and an owned response before the 15-minute committed-loss budget is exhausted. Re-measure if throughput, storage, change rate or cadence differs. Wall-clock age during the frozen bootstrap and committed-data loss after writes resume are separate recorded measures.

The checked-in hourly timer, two-hour alert example and age-only expiry do **not** implement this policy. Production scheduling, alerting, retention tiers, holds/deletion replay and repository maintenance remain engineering gates; this document does not claim to install them or to provide an automatic write lock. Keep expiry/GC disabled until qualified. Do not admit production writes merely because the same-host performance gates are closed.

## Replacement or reseed

Set the repository's admission state back to **BLOCKED** before disconnecting/replacing it. Freeze OFC writers and retain the prior verified point where possible. Record a new storage/repository generation, provision independent storage and protected recovery-key access, and repeat **all five steps** using the replacement location. Verify a complete restore from the new location even when files were copied from an old repository. Do not rely on old inode identities, old CURRENT contents or a manifest-only check. Only a new signed verification/admission record can reopen writes; existing unrelated release approvals are not silently expanded by this procedure.
