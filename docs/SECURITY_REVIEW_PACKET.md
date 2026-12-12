# API image security review packet

Prepared for independent review; no risk acceptance is recorded. This packet describes scanner findings and preliminary reachability reasoning, not an exploitability verdict.

For tested runtime `4b88169b4abf637dedbb62449cc496065d95d96b`, use the exact bundle/checksum in [the scorecard](RELEASE_SCORECARD.md) and its `qualification/SECURITY_REVIEW_DELTA.md`, `fresh-image-scans/` and SBOMs. The historical scans below describe the earlier reference, not a new scan of the current candidate. Independent sign-off, all 47 recorded high API-image findings, container-level NNP and firewall qualification remain open despite closure of the steady-state same-host backup/recovery gates. See [the remaining qualification handoff](QUALIFICATION_HANDOFF.md) for review scope and ownership.

Reference candidate: `e99ef658b89ec75b5f21875a87385216251925f5`. Reference API image configuration digest: `sha256:528b1b82477d646b7eb887ef4f126243097f5085adc9899871429186df9120d4`. These locally built images have no registry manifest digest; the bundle manifest records image IDs and the image archive checksum.

Scanner: Trivy 0.77.0, image `aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36`. Database schema 2; updated 2026-12-09 13:20:02 UTC, downloaded 19:58:00 UTC, next update 2026-12-10 13:20:02 UTC. See the captured scanner metadata for subsecond timestamps.

A fresh pull returned the existing Python 3.12 slim base digest `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`. A no-cache rebuild repeated apt update/upgrade and the hash-locked Python installation. Refreshed trial image: `sha256:2aef84d3fecd234337ac17ca8f813212afb9359813347dfa5cdc210b50791fdd`. No distro or model substitution was made.

| Scan | Critical | High | Medium | Low | Unknown | High with advertised fix |
|---|---:|---:|---:|---:|---:|---:|
| Reference exact image | 0 | 47 | 60 | 69 | 17 | 0 |
| Refreshed trial | 0 | 47 | 60 | 69 | 17 | 0 |

The 47 high package instances represent 11 unique CVEs. All remain unresolved. Empty fixed-version fields mean the scan database advertises no fixed Debian package for the installed release; they do not prove that no upstream remediation exists. Raw before data is preserved in the reference bundle; refreshed JSON/SBOM, exact package versions, metadata and build log are under `evidence/followup/`. `high-findings.csv` enumerates all 94 before/after instances.

| CVE | Packages (installed versions in CSV) | Scanner description | Fix |
|---|---|---|---|
| CVE-2026-76642 | bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount, util-linux | util-linux: util-linux: failed external mount helper still runs privileged X-mount post-hooks | None advertised |
| CVE-2026-78408 | bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount, util-linux | util-linux: util-linux: nsenter --join-cgroup leaks root cgroup migration authority | None advertised |
| CVE-2026-78409 | bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount, util-linux | util-linux: util-linux: X-mount.subdir detached-tree resolution can escape via intermediate symlinks | None advertised |
| CVE-2026-78410 | bsdutils, libblkid1, liblastlog2-2, libmount1, libsmartcols1, libuuid1, login, mount, util-linux | util-linux: util-linux: restricted bind mounts do not pin the source, allowing X-mount.owner/group/mode redirection | None advertised |
| CVE-2026-54369 | libacl1 | acl: Symlink traversal privilege escalation via libacl functions | None advertised |
| CVE-2025-69720 | libncursesw6, libtinfo6, ncurses-base, ncurses-bin | ncurses: ncurses: Buffer overflow vulnerability may lead to arbitrary code execution. | None advertised |
| CVE-2026-119373 | libsqlite3-0 | sqlite: sqlite: Denial of service via heap-based buffer overflow in FTS5 | None advertised |
| CVE-2026-119374 | libsqlite3-0 | sqlite: sqlite: Arbitrary code execution via corrupted FTS5 index | None advertised |
| CVE-2026-119379 | libsqlite3-0 | sqlite: sqlite: Arbitrary code execution via crafted session changesets | None advertised |
| CVE-2026-16742 | libsystemd0, libudev1 | systemd: systemd-homed: Local privilege escalation via missing home-record signature verification | None advertised |
| CVE-2026-9538 | perl-base | perl-Archive-Tar: perl-Archive-Tar: Denial of Service via crafted tar header with large entry size | None advertised |

## Remaining exposure and review priorities

- SQLite is loaded by the application and by supported SQLite connectors. Treat its three findings as relevant until the reviewer checks the CVE preconditions against metadata operations and read-only external query paths. Source allowlists, an SQL authorizer, row/time limits and restricted inputs reduce exposure but are not memory-safety fixes. In particular, read-only access does not make malicious database content safe.
- util-linux mount/nsenter paths are not called by OFC. Non-root UID 10001, no capabilities, read-only root, seccomp and effective no-new-privileges restrict privileged paths. This is a mitigation argument requiring independent validation, not a finding dismissal.
- libacl, ncurses, systemd/udev libraries and Perl are present as OS dependencies; OFC does not start systemd, udev or Perl or offer an interactive terminal. Confirm dependency/loading paths and advisory preconditions; installed-package presence remains recorded.
- Validate the Snap entrypoint NNP workaround (Docker container flag false, workload/health probes NNP=1), administrative exec limitation, effective UID/capabilities on each service, backup/restore access, HTTP authentication/CSRF, cross-project and transitive source checks, immutable approvals, credential binding, bounded parsers/queries and network policy.
- Firewall enforcement, real-model qualification, independent acceptance and production approval remain separate open gates. No scanner suppression or waiver was added.

Primary references: [Debian security tracker](https://security-tracker.debian.org/tracker/), [SQLite CVE-2026-119373 vendor analysis](https://access.redhat.com/security/cve/cve-2026-119373), [Snap Docker known limitation](https://github.com/canonical/docker-snap), [AppArmor stack intersection](https://apparmor.net/man/master/aa_stack_profile/). The SQLite reference describes FTS5-specific prerequisites; this packet does not infer non-exploitability from those prerequisites alone.

Reviewer deliverable: record each unresolved finding as remediation required, demonstrated non-applicability with evidence, or an explicitly approved time-limited exception. Identify the reviewer, date, exact candidate/image/bundle and retest/expiry conditions. A reviewer has not yet been assigned or contacted.
