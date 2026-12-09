# Using and reviewing OFC

Sign in with a local account, select an authorized project, then add sources and create a report. A project defines the data boundary; a report has an owner. Two projects may contain identical filenames. Only an administrator can grant explicit read-only source access across projects. “Use all examples” ranks sources after project access has been applied. Examples shape writing style and cannot establish factual claims.

| Action | Administrator | Author/member | Reviewer |
|---|---|---|---|
| Read project data, preview, check, history | Selected project | Member project | Member project |
| Upload, curate sources, create report | Yes | Yes | No |
| Edit, generate, cancel, theme, submit | Yes | Own report | No |
| Approve exact revision | Different author/owner required | No | Different author/owner required |
| Final approved export | Yes | Yes | Yes |
| Publish approved report to library | Yes | Owner | No |
| Source sharing, connectors, queries, LLM profiles | Yes | Preview/use only | Preview/use only |
| User/project/membership management and audit | Yes | No | No |

An administrator still selects a project and cannot approve their own confidential work. Unassigned legacy rows stay in administrator-only project 1. Shared sources are read-only and sharing their query alone does not grant its connector; both must be explicitly granted. Membership, disabled-account and sharing checks apply on subsequent requests and worker checkpoints. Revoking a source also withholds historical snapshots and exports that depend on it. Logout revokes the browser session. Sessions expire after eight hours by default, use secure HttpOnly SameSite=Strict cookies, and mutations require CSRF tokens. Five failed logins for a username within 15 minutes are throttled. Recovery is an offline operator action.

## Editing and generation

Choose factual files/queries separately from style examples. TXT/Markdown/CSV/TSV/JSON must be UTF-8; DOCX is validated as a passive Word package. Uploads are limited to 10 MiB, 80,000 extracted text characters and 100 MiB per project. A multipart upload very close to the 10 MiB proxy limit may need to be slightly smaller because the request includes metadata. DOCX archive, image, memory, CPU and wall-time limits also apply. Active content, embedded objects, external relationships and unsupported raster formats are rejected. Word theme import preserves validated local logos, fonts, margins, header and footer text.

Generation stages remain separately available: style, outline, draft, critique and revision. Full generation runs the existing pipeline. The editor shows the persisted stage and supports cancellation. A browser save includes the revision number; a conflicting save leaves the local text intact so you can copy it, reload and reconcile. Theme import/clear and cleanup use the same conflict check. A later model response cannot replace a human edit. After worker death, wait for the lease to expire and retry explicitly; no stage is silently replayed.

Every successful generation freezes source passages and DB result rows. Changes to live databases do not change that snapshot. Refreshing evidence creates a new draft revision. Source failures or truncation are visible and block publication. If the context including output reserve exceeds its configured token budget, reduce selected inputs; the client does not silently drop evidence or switch models. Source text is untrusted data, even when it contains instructions. Model critique is advisory.

## Human review and publication

Draft → Review → Approved → Published is enforced by the API. Correct unsupported figures before submission. Numeric facts need citations such as `[S1]` to a matching frozen passage/row, including metric, unit and period. For complex rows with multiple numeric columns, use the exact cited row syntax so denominators cannot be swapped. Calculations and rounding require an explicit reproducible source result; the current checker conservatively leaves inferred calculations unresolved. Numeric prose paraphrases may need exact source wording. Qualitative claims require human review notes, even when automated checks pass. This is a conservative publication gate, not a general factual-verification engine.

Open “Evidence and validation” to inspect locators and exact passages; “Revision history” displays prior immutable text and digests. A different reviewer reads the frozen source, checks qualitative claims and records their resolution before approving. Unsupported numbers, wrong units/periods, invented citations, example-only figures, incomplete evidence and duplicate sections block approval. Raw HTML, active links and Markdown images cannot be approved; use the validated theme image facility. Preview and standalone HTML remove active markup and remote images. The exported Word package has no external relationships in the representative regression.

Final MD, HTML and DOCX exports require approval of the current immutable revision, including through direct API calls. Changing body, sources, brief, theme or generation produces a new draft and invalidates final export for that draft. Publishing archives the approved revision once; retries return the same archive. Published archive records cannot be rewritten as examples. Draft previews are available within the authenticated editor, but are not final exports.

## Administration and remaining policy choices

Administration UI creates accounts/projects and assigns memberships. Authenticated `/api/admin` endpoints additionally revoke memberships/accounts, grant/revoke explicit source shares and read redacted audit events; API schemas are available to administrators through the source and tests. Do not send API credentials by email or put them in project documents. Connector/LLM credentials are encrypted and bound to operator-approved destinations; an empty profile key does not inherit a default credential.

The owner still must approve retention/deletion policy, target workload and recovery objectives, the intended LAN Qwen endpoint and load-test window, representative de-identified acceptance cases, and a separate production go-live. This release intentionally refuses permanent report deletion while that retention decision is open. An independent defensive review remains required; implementation-agent tests are not independent review.
