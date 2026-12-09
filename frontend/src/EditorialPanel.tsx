import { useEffect, useState } from "react";
import { api, authRequest, ReportProject } from "./api";

type Evidence = { snapshot: { sources?: { citation: string; locator: string; text: string }[] }; validation: { ok: boolean; issues: { message: string }[]; checks_run: string[]; limitations: string[] } };
export default function EditorialPanel({ report, onChange }: { report: ReportProject; onChange: (report: ReportProject) => void }) {
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [history, setHistory] = useState<{id:number;number:number;author_id:number;body_md:string;digest:string}[]>([]);
  const [resolution, setResolution] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [role, setRole] = useState("");
  useEffect(() => { void authRequest<{role: string}>("/api/auth/me").then(r => setRole(r.role)); }, []);
  useEffect(() => {
    void authRequest<typeof history>(`/api/reports/${report.id}/revisions`).then(setHistory).catch(e => setError(String(e)));
    void authRequest<Evidence>(`/api/reports/${report.id}/evidence`).then(setEvidence).catch(e => setError(String(e)));
  }, [report.id, report.version, report.editorial_status]);
  async function transition(action: string) {
    setBusy(true); setError("");
    try {
      await authRequest(`/api/reports/${report.id}/${action}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: report.version, resolution }) });
      onChange(await api.getReport(report.id));
    } catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  return <section className="card editorial-panel" aria-label="Publication review">
    <h2>Publication review</h2>
    <p>Revision {report.version} · <strong>{report.editorial_status}</strong>. Approval applies to this revision and its frozen evidence.</p>
    <div className="row">
      {role !== "reviewer" && <button disabled={busy} onClick={() => void transition("snapshot")}>Refresh evidence snapshot</button>}
      {role !== "reviewer" && <button disabled={busy || report.editorial_status !== "draft"} onClick={() => void transition("review")}>Submit for review</button>}
      {(role === "reviewer" || role === "admin") && <button disabled={busy || report.editorial_status !== "review" || !resolution.trim()} onClick={() => void transition("approve")}>Approve revision</button>}
      {role !== "reviewer" && <button disabled={busy || report.editorial_status !== "approved"} onClick={() => void transition("publish")}>Publish to library</button>}
    </div>
    {(role === "reviewer" || role === "admin") && <label>Qualitative review notes<textarea aria-label="Qualitative review notes" value={resolution} onChange={e => setResolution(e.target.value)} placeholder="Record how you resolved qualitative claims. A different reviewer must approve." /></label>}
    {error && <p role="alert">{error}</p>}
    <details><summary>Revision history</summary>{history.map(r => <details key={r.id}><summary>Revision {r.number} · author {r.author_id}</summary><pre>{r.body_md}</pre><small>Digest: {r.digest}</small></details>)}</details>
    <details><summary>Evidence and validation</summary>
      {evidence?.validation.issues.map((issue, i) => <p role="status" key={i}>{issue.message}</p>)}
      <p>{evidence?.validation.checks_run.join(", ")}</p>
      {evidence?.validation.limitations.map((text, i) => <p key={i}>{text}</p>)}
      {evidence?.snapshot.sources?.map(s => <article key={s.citation}><strong>[{s.citation}] {s.locator}</strong><pre>{s.text}</pre></article>)}
    </details>
  </section>;
}
