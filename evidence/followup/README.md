# Follow-up evidence provenance

`reference.json` binds the preserved e99 reference tar and scorecard. No file in that reference checkout/bundle was rewritten. `nnp-investigation.json`, `strict-compose-failure.*` and kernel logs capture the strict startup root cause. `rejected-stacked-profile.yml` and stacking logs describe a rejected experiment, not a deployment option.

`entrypoint-recovery.*` is a failed diagnostic rehearsal: the large fixture exceeded the provisional burst latency target and aborted before recovery. `recovery-rehearsal2.*` exposed a harness comparison error (one newly appended readiness audit event), which was corrected by checking the complete original audit prefix. `recovery-rehearsal3.*` passes functional restore and previous-candidate recovery while retaining a latency target miss. These use e99 runtime images with follow-up scripts under development; they are not final-candidate tests. `rehearsal-summary.json` gives exact dataset bytes and timings. `recovery-rehearsal.*` also retains failed exploratory overlay startup output; it is not acceptance evidence.

Before image data is from the exact e99 bundle's qualification scan. `high-findings.csv` lists every high before/after package instance. `refreshed/` is the no-cache base-refresh experiment with its own image ID. Scanner/DB timestamps and build/package logs are adjacent. Final-candidate scans/SBOM are placed in its release bundle, not silently substituted into these historical files.

Spark and Spock serving traces are deliberately separate. Only selected non-secret configuration and read-only metadata were captured. A catalog, 401 response, missing-blob filename, or configured alias is not a successful inference/model-artifact qualification.

`capacity-preflight.json` records insufficient separate NVMe-root storage for a safe 100 GiB trial. Accepted owner decisions and newly identified implementation gaps are in `docs/OPERATOR_DECISIONS.md`.
