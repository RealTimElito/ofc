import { useEffect, useState } from "react";
import { api, authRequest, ReportProject } from "./api";
import EvidenceNavigator from "./EvidenceNavigator";

export default function EditorialPanel({ report, onChange }: { report: ReportProject; onChange: (report: ReportProject) => void }) {
  const [resolution, setResolution] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [role, setRole] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    void authRequest<{role: string}>("/api/auth/me", { signal: abort.signal }).then(r => { if (!abort.signal.aborted) setRole(r.role); }).catch(e => { if (!abort.signal.aborted) setError(String(e)); });
    return () => abort.abort();
  }, []);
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
    <EvidenceNavigator key={`${report.id}:${report.current_revision_id}:${report.version}`} reportId={report.id} currentRevisionId={report.current_revision_id} />
  </section>;
}
