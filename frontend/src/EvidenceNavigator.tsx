import { useEffect, useRef, useState } from "react";
import { authRequest } from "./api";

type Revision = { id: number; number: number; digest: string; author_id: number };
type Passage = { citation: string; locator: string; text: string };
type Candidate = Passage & {
  kind: string; source_id: number; columns: string[] | null;
  values: Record<string, unknown> | null; context: Passage[]; score: number | null;
};
type Evidence = {
  contract_version: number; report_id: number;
  revision: { id: number; number: number; digest: string }; snapshot_digest: string;
  body_md: string;
  validation: { ok: boolean; issues: { message: string }[]; checks_run: string[]; limitations: string[] };
  mode: "direct" | "keyword" | "hybrid" | "unavailable";
  hybrid_available: boolean; unavailable_reason: string | null; candidates: Candidate[];
};

function valueText(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value) ?? "";
}

/** Only this selected immutable revision supplies text and locators to the reviewer. */
export default function EvidenceNavigator({ reportId, currentRevisionId }: {
  reportId: number; currentRevisionId: number | null;
}) {
  const [revisionId, setRevisionId] = useState(currentRevisionId);
  const [history, setHistory] = useState<Revision[]>([]);
  const [metadata, setMetadata] = useState<Evidence | null>(null);
  const [result, setResult] = useState<Evidence | null>(null);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"keyword" | "hybrid">("keyword");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [pendingKind, setPendingKind] = useState<"citation" | "search">("search");
  const [reload, setReload] = useState(0);
  const request = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const body = useRef<HTMLDivElement>(null);
  const resultsHeading = useRef<HTMLHeadingElement>(null);
  const endpoint = `/api/reports/${reportId}/revisions/${revisionId}/evidence`;

  function cancel() {
    request.current += 1;
    controller.current?.abort();
  }
  function clearSearch() {
    cancel(); setResult(null); setLoading(false); setNotice("");
  }
  function checkIdentity(data: Evidence, expected?: Evidence) {
    if (data.contract_version !== 1 || data.report_id !== reportId || data.revision.id !== revisionId ||
      (expected && (data.snapshot_digest !== expected.snapshot_digest || data.revision.digest !== expected.revision.digest))) {
      throw new Error("Evidence identity changed. Reload the selected revision.");
    }
  }

  useEffect(() => {
    cancel();
    const active = request.current;
    const abort = new AbortController(); controller.current = abort;
    setMetadata(null); setResult(null); setError(""); setNotice("");
    setQuery(""); setMode("keyword");
    if (revisionId === null) { setLoading(false); return () => cancel(); }
    setLoading(true);
    void Promise.all([
      authRequest<Evidence>(endpoint, { signal: abort.signal }),
      authRequest<Revision[]>(`/api/reports/${reportId}/revisions`, { signal: abort.signal }),
    ]).then(([data, revisions]) => {
      if (request.current !== active) return;
      checkIdentity(data);
      const selected = revisions.find(r => r.id === revisionId);
      if (!selected || selected.digest !== data.revision.digest) throw new Error("Revision history does not match the evidence.");
      setHistory(revisions); setMetadata(data);
    }).catch(e => {
      if (request.current === active) { setMetadata(null); setResult(null); setError(String(e)); }
    }).finally(() => { if (request.current === active) setLoading(false); });
    return () => cancel();
  }, [reportId, revisionId, reload]);

  async function retrieve(citation?: string) {
    if (!metadata || (!citation && !query.trim())) return;
    cancel(); const active = request.current;
    const abort = new AbortController(); controller.current = abort;
    setPendingKind(citation ? "citation" : "search");
    setLoading(true); setError(""); setNotice(""); setResult(null);
    try {
      const data = await authRequest<Evidence>(citation ? `${endpoint}?citation=${encodeURIComponent(citation)}` : `${endpoint}/search`,
        citation ? { signal: abort.signal } : {
          method: "POST", signal: abort.signal, headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: query.trim(), mode }),
        });
      if (request.current !== active) return;
      checkIdentity(data, metadata);
      if ((citation && (data.mode !== "direct" || data.candidates.length !== 1 || data.candidates[0].citation !== citation)) ||
        (!citation && data.mode !== mode && data.mode !== "unavailable") || data.candidates.length > 5) {
        throw new Error("Unexpected evidence response. Reload the selected revision.");
      }
      setResult(data);

    } catch (e) {
      if (request.current === active) {
        setResult(null); setMetadata(null); setQuery(""); setError(String(e));
      }
    } finally { if (request.current === active) setLoading(false); }
  }

  useEffect(() => {
    if (!result || loading) return;
    // Move only after the new evidence has rendered, including for repeated opens.
    resultsHeading.current?.focus({ preventScroll: true });
    resultsHeading.current?.scrollIntoView({ block: "start", behavior: "instant" });
  }, [result, loading]);

  function useSelection() {
    const selection = window.getSelection();
    if (!selection || !selection.rangeCount || !body.current?.contains(selection.getRangeAt(0).commonAncestorContainer) || !selection.toString().trim()) {
      setNotice("Select text in the frozen revision, or enter a claim below."); return;
    }
    clearSearch();
    setQuery(selection.toString().trim().slice(0, 1000));
  }

  return <section className="evidence-navigator" aria-label="Revision evidence">
    <h3>Frozen revision evidence</h3>
    {currentRevisionId === null ? <p>No frozen revision is available. Create an evidence snapshot before review.</p> : <>
      <label>Evidence revision
        <select aria-label="Evidence revision" value={revisionId ?? ""} onChange={event => {
          clearSearch(); setMetadata(null); setQuery(""); setRevisionId(Number(event.target.value));
        }}>
          {history.length ? history.map(r => <option key={r.id} value={r.id}>Revision {r.number} · author {r.author_id}{r.id === currentRevisionId ? " · current" : ""}</option>) :
            <option value={currentRevisionId}>Current revision</option>}
        </select>
      </label>
      {revisionId !== currentRevisionId && <p role="note">You are viewing a historical revision. Approval controls above still apply to the current report revision.</p>}
      {error && <div role="alert"><p>{error}</p><button type="button" onClick={() => setReload(value => value + 1)}>Reload evidence</button></div>}
      {loading && !metadata && <p role="status">Loading frozen evidence…</p>}
      {metadata && <>
        <p>Revision {metadata.revision.number} (ID {metadata.revision.id}) · snapshot <code>{metadata.snapshot_digest}</code></p>
        <details><summary>Revision digest and validation</summary>
          <p>Revision digest: <code>{metadata.revision.digest}</code></p>
          {metadata.validation.issues.map((issue, i) => <p key={i}>{issue.message}</p>)}
          <p>{metadata.validation.checks_run.join(", ")}</p>
          {metadata.validation.limitations.map((text, i) => <p key={i}>{text}</p>)}
        </details>
        <p>Click a citation for its exact frozen source. Search suggestions require your judgment and do not change the report or resolve unsupported claims.</p>
        <div ref={body} className="frozen-revision" aria-label="Frozen revision text">
          {metadata.body_md.split(/(\[S\d+\])/g).map((text, i) => /^\[S\d+\]$/.test(text) ?
            <button type="button" className="citation-link" key={i} onClick={() => void retrieve(text.slice(1, -1))} aria-label={`Open citation ${text}`}>{text}</button> : text)}
        </div>
        <button type="button" onClick={useSelection}>Use selected claim</button>
        {notice && <p role="status">{notice}</p>}
        <form onSubmit={event => { event.preventDefault(); void retrieve(); }}>
          <label>Claim to find in frozen evidence
            <textarea aria-label="Claim to find in frozen evidence" maxLength={1000} value={query} onChange={event => { clearSearch(); setQuery(event.target.value); }} />
          </label>
          <label>Search mode
            <select aria-label="Search mode" value={mode} onChange={event => { clearSearch(); setMode(event.target.value as "keyword" | "hybrid"); }}>
              <option value="keyword">Keyword</option>
              <option value="hybrid" disabled={!metadata.hybrid_available}>Hybrid{metadata.hybrid_available ? "" : " (unavailable)"}</option>
            </select>
          </label>
          {!metadata.hybrid_available && <p>Hybrid unavailable: {metadata.unavailable_reason || "No verified local encoder is configured."} Keyword search remains available.</p>}
          <button type="submit" disabled={loading || !query.trim()}>Find candidate passages</button>
        </form>
      </>}
      <div aria-live="polite" aria-busy={loading}>
        <h4 ref={resultsHeading} tabIndex={-1}>{result?.mode === "direct" ? "Exact cited evidence" : "Candidate passages"}</h4>
        {loading && metadata && <p role="status">{pendingKind === "search" ? "Searching…" : "Opening cited evidence…"}</p>}
        {result && <>
          <p>Revision {result.revision.number} · {result.mode === "direct" ? "Direct citation" : `${result.mode} search`}</p>
          {result.mode === "unavailable" ? <p>Hybrid unavailable: {result.unavailable_reason || "The verified encoder is unavailable."} Select Keyword to search.</p> :
            !result.candidates.length && <p>No matching frozen evidence. The claim remains unchanged and may be unsupported.</p>}
          {result.candidates.map(candidate => <article className="evidence-passage" key={`${candidate.kind}:${candidate.source_id}:${candidate.citation}:${candidate.locator}`}>
            <h5>{result.mode === "direct" ? "Exact citation" : "Candidate passage"} [{candidate.citation}]</h5>
            <p>{candidate.kind}:{candidate.source_id} · {candidate.locator} · revision {result.revision.number}</p>
            <pre>{candidate.text}</pre>
            {!!candidate.columns?.length && <div className="evidence-table"><table><caption>Frozen SQL row values</caption>
              <thead><tr>{candidate.columns.map(column => <th scope="col" key={column}>{column}</th>)}</tr></thead>
              <tbody><tr>{candidate.columns.map(column => <td key={column}>{valueText(candidate.values?.[column])}</td>)}</tr></tbody>
            </table></div>}
            {result.mode !== "direct" && <button type="button" onClick={() => void retrieve(candidate.citation)}>Open exact citation [{candidate.citation}]</button>}
            {candidate.score !== null && <small>Ranking score {candidate.score.toFixed(4)}; this is not a confidence or approval score.</small>}
            {!!candidate.context.length && <details><summary>Adjacent frozen context</summary>{candidate.context.map(context => <div key={context.citation}>
              <button type="button" onClick={() => void retrieve(context.citation)}>[{context.citation}] {context.locator}</button><pre>{context.text}</pre>
            </div>)}</details>}
          </article>)}
        </>}
      </div>
    </>}
  </section>;
}
