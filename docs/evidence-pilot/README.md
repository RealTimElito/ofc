# Reviewer evidence pilot

Publication review now includes a navigator for the selected immutable revision.
Click a citation to open the exact frozen source and locator, or search for a
claim with Keyword. Search results are candidate passages, not support verdicts.
Source text, SQL columns and values remain visible for human judgment. Historical
browsing is labelled; approval still applies to the current submitted revision.

Direct navigation and keyword search run offline in the core bundle. Hybrid is
optional and disabled by default; keep `OFC_EVIDENCE_HYBRID=false` for the practice
session. See [ENCODER.md](ENCODER.md) for its separate artifact and runtime gates.
No database migration or persistent search index is introduced.

Access is checked against the exact workspace, revision and source grants before
and after retrieval. Missing, corrupt or revoked evidence is withheld. A missing
citation has no replacement. Search cannot edit, attest support, approve or export.
The POST search route requires a session and CSRF token. Queries and passages are
excluded from application telemetry; retain disabled HTTP access logging.

The pilot rejects snapshots exceeding 2 MiB or 5,000 passages, passages exceeding
64 KiB, and excessive validation work. These are explicit 413 responses rather
than silent truncation. At most two retrieval operations run simultaneously.

## Reproduction

Use the pinned requirements, Node 22 and the safe SQLite library built by the API
Dockerfile. The existing CI workflow runs the full disposable release tests and
dependency scans. With those dependencies installed:

```sh
OFC_PYTHON=.venv/bin/python scripts/release-test --full --scan --output-dir release/review
```

On hosts with the documented Snap Docker/AppArmor startup limitation, the existing
`--snap-entrypoint-nnp` profile is diagnostic only. Container-level no-new-privileges
remains mandatory for production. Do not repair Docker or change firewall rules as
part of this pilot. Use isolated storage, ports and synthetic inputs.

The public branch contains application code and independent core regressions.
Held-out research inputs, gold labels, corpus-derived scripts and their original
Git history are deliberately excluded. Their checksummed evidence remains in the
operator's sealed archive. Public CI does not claim to rerun that sealed study.
Do not distribute the sealed source archive or answer key to UAT participants.

[CONTRACT.md](CONTRACT.md) documents the API/UI boundary; [REVIEW.md](REVIEW.md)
records the implementation review. [UAT.md](UAT.md) gives the common practice
instructions and completion procedure. Practice usability does not establish a
hybrid speedup or close the real-model performance gate.

## Disable and rollback

Set `OFC_EVIDENCE_HYBRID=false` and restart only the disposable pilot instance to
clear optional model/vector state. Direct citations, keyword search and normal
publication controls remain available. No database rollback is involved. To revert
the entire feature, test the preserved baseline images against a disposable copy.
Preserve earlier sealed bundles and recovery evidence.

Production still requires replacement-host recovery, the verified Qwen endpoint
and artifact plus an agreed load window, independent security review, container
NNP repair, firewall qualification, UAT, retention-operation qualification and
an explicit go-live decision. This PR authorizes none of those deployments.
