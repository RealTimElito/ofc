import EditorialPanel from "../EditorialPanel";
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link, useParams } from "react-router-dom";
import {
  api,
  CheckResult,
  LibraryDocument,
  LlmProfile,
  PipelineRun,
  ReportProject,
  ReportTheme,
  SavedQuery,
  UploadedFile,
} from "../api";
import { markdownToHtml } from "../markdownPreview";
import { applyMarkdownAction, MdAction } from "../markdownToolbar";

type ExampleOption = {
  key: string;
  kind: "file" | "document";
  id: number;
  label: string;
  meta: string;
};

type ThemeOption = {
  key: string;
  kind: "file" | "document";
  id: number;
  label: string;
  meta: string;
};

type BodyView = "split" | "edit" | "preview";

/** Pre-generate LLM reachability from ping /models. */
type LlmHealth = "idle" | "checking" | "ok" | "unreachable" | "empty" | "blocked";

const EMPTY_THEME: ReportTheme = {
  heading_font: null,
  body_font: null,
  header_text: "",
  footer_text: "",
  header_logo: null,
  footer_logo: null,
  source_label: "",
};

const STAGE_LABELS: Record<string, string> = {
  queued: "Queued",
  style_notes: "Extracting style notes",
  outlining: "Writing outline",
  outlined: "Outline ready",
  drafting: "Writing draft",
  drafted: "Draft ready",
  critiquing: "Running critique",
  critiqued: "Critique ready",
  revising: "Revising draft",
  ready: "Ready",
  error: "Stopped with an error",
  cancelled: "Cancelled",
  draft: "Draft",
  done: "Done",
};

const RUN_STAGE_LABELS: Record<string, string> = {
  style_notes: "style notes",
  outline: "outline",
  draft: "draft",
  critique: "critique",
  revise: "revise",
};

function stageProgressLabel(status: string): string {
  return STAGE_LABELS[status] ?? status.replace(/_/g, " ");
}

function runStageLabel(stage: string): string {
  return RUN_STAGE_LABELS[stage] ?? stage.replace(/_/g, " ");
}

function normalizeReport(r: ReportProject): ReportProject {
  return {
    ...r,
    document_ids: r.document_ids ?? [],
    example_file_ids: r.example_file_ids ?? [],
    use_all_examples: r.use_all_examples ?? true,
    style_notes_key: r.style_notes_key ?? "",
    theme: r.theme ?? EMPTY_THEME,
  };
}

function themeIsSet(theme: ReportTheme | undefined): boolean {
  if (!theme) return false;
  return Boolean(
    theme.source_label ||
      theme.heading_font ||
      theme.body_font ||
      theme.header_text ||
      theme.footer_text ||
      theme.header_logo ||
      theme.footer_logo ||
      theme.body_size_pt != null ||
      theme.heading_size_pt != null ||
      theme.title_size_pt != null ||
      theme.margin_top_in != null ||
      theme.margin_bottom_in != null ||
      theme.margin_left_in != null ||
      theme.margin_right_in != null,
  );
}

/** Match HTML export font stacks (browser may still substitute missing faces). */
function cssFontStack(name: string | null | undefined, fallback: string): string {
  if (!name) return fallback;
  const safe = name.replace(/\\/g, "").replace(/"/g, "");
  return `"${safe}", ${fallback}`;
}

function marginRem(inches: number | null | undefined, defaultRem: number): string {
  if (inches == null) return `${defaultRem}rem`;
  const n = Number(inches);
  if (!Number.isFinite(n)) return `${defaultRem}rem`;
  return `${Math.max(0.5, n * 1.1).toFixed(2)}rem`;
}

const FORMAT_ACTIONS: { action: MdAction; label: string; title: string }[] = [
  { action: "bold", label: "B", title: "Bold" },
  { action: "italic", label: "I", title: "Italic" },
  { action: "h1", label: "H1", title: "Heading 1" },
  { action: "h2", label: "H2", title: "Heading 2" },
  { action: "h3", label: "H3", title: "Heading 3" },
  { action: "ul", label: "• List", title: "Bullet list" },
  { action: "ol", label: "1. List", title: "Numbered list" },
  { action: "link", label: "Link", title: "Insert link" },
  { action: "code", label: "</>", title: "Inline code" },
];

export default function ReportEditorPage() {
  const { id } = useParams();
  const reportId = Number(id);
  const [report, setReport] = useState<ReportProject | null>(null);
  const [files, setFiles] = useState<UploadedFile[]>([]);
  const [documents, setDocuments] = useState<LibraryDocument[]>([]);
  const [queries, setQueries] = useState<SavedQuery[]>([]);
  const [profiles, setProfiles] = useState<LlmProfile[]>([]);
  const [busy, setBusy] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [pipelineStatus, setPipelineStatus] = useState<string | null>(null);
  const [latestFinishedRun, setLatestFinishedRun] = useState<PipelineRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastErrorRun, setLastErrorRun] = useState<PipelineRun | null>(null);
  const [cancelRequested, setCancelRequested] = useState(false);
  const [llmHealth, setLlmHealth] = useState<LlmHealth>("idle");
  const [llmHealthDetail, setLlmHealthDetail] = useState<string | null>(null);
  const [styleNotesStale, setStyleNotesStale] = useState(false);
  const [tab, setTab] = useState<"body" | "outline" | "critique" | "style" | "check">("body");
  const [bodyView, setBodyView] = useState<BodyView>("split");
  const [previewOpen, setPreviewOpen] = useState(true);
  const [exampleSearch, setExampleSearch] = useState("");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [themeSearch, setThemeSearch] = useState("");
  const [themePickerOpen, setThemePickerOpen] = useState(false);
  const [checkResult, setCheckResult] = useState<CheckResult | null>(null);
  const [checking, setChecking] = useState(false);
  const pickerRef = useRef<HTMLDivElement>(null);
  const themePickerRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLTextAreaElement>(null);

  async function load() {
    const [r, f, d, q, p] = await Promise.all([
      api.getReport(reportId),
      api.listFiles(),
      api.listDocuments(),
      api.listQueries(),
      api.listProfiles(),
    ]);
    setReport(normalizeReport(r));
    setFiles(f);
    setDocuments(d);
    setQueries(q);
    setProfiles(p);
    if (r.status === "error") {
      await loadLastErrorRun(r.id);
    } else {
      setLastErrorRun(null);
    }
    await refreshStyleStale(r.id);
  }

  async function refreshStyleStale(id: number) {
    try {
      const preview = await api.contextPreview(id);
      setStyleNotesStale(Boolean(preview.style_notes_stale));
    } catch {
      setStyleNotesStale(false);
    }
  }

  async function loadLastErrorRun(id: number) {
    try {
      const runs = await api.listReportRuns(id, { limit: 1, errorsOnly: true });
      setLastErrorRun(runs[0] ?? null);
    } catch {
      setLastErrorRun(null);
    }
  }

  async function checkLlm(profileId: number | null) {
    setLlmHealth("checking");
    setLlmHealthDetail(null);
    try {
      const result =
        profileId != null ? await api.pingProfile(profileId) : await api.pingDefault();
      if (!result.ok) {
        setLlmHealth("unreachable");
        setLlmHealthDetail(`Endpoint returned HTTP ${result.status_code}.`);
        return;
      }
      if (result.model_count === 0) {
        setLlmHealth("empty");
        setLlmHealthDetail(
          "Endpoint is reachable but lists no models. Pull or load a model before generating.",
        );
        return;
      }
      setLlmHealth("ok");
      setLlmHealthDetail(
        result.model_count != null ? `${result.model_count} model(s) listed.` : null,
      );
    } catch (e) {
      // The read-only pilot gateway intentionally blocks the model health POST.
      // Keep this distinct from an unavailable configured model.
      const status = e instanceof Error ? (e as Error & { status?: number }).status : undefined;
      if (status === 405 || (e instanceof Error && /\b405\b|method not allowed/i.test(e.message))) {
        setLlmHealth("blocked");
        setLlmHealthDetail("The pilot gateway blocks model health checks (HTTP 405); hybrid search remains disabled.");
        return;
      }
      setLlmHealth("unreachable");
      setLlmHealthDetail(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [reportId]);

  useEffect(() => {
    if (!report) return;
    void checkLlm(report.llm_profile_id);
  }, [report?.id, report?.llm_profile_id]);

  // Resume progress UI if a background generate is still running after refresh.
  useEffect(() => {
    if (!reportId || generating) return;
    let cancelled = false;
    void (async () => {
      try {
        const snap = await api.generateStatus(reportId);
        if (cancelled || !snap.active) return;
        setGenerating(true);
        setBusy(true);
        setPipelineStatus(snap.status);
        setCancelRequested(snap.cancel_requested);
      } catch {
        /* ignore */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [reportId, report?.status]);

  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (!pickerRef.current?.contains(e.target as Node)) setPickerOpen(false);
      if (!themePickerRef.current?.contains(e.target as Node)) setThemePickerOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    if (!generating || !reportId) {
      setPipelineStatus(null);
      setLatestFinishedRun(null);
      return;
    }

    let cancelled = false;

    async function pollProgress() {
      try {
        const [r, runs, snap] = await Promise.all([
          api.getReport(reportId),
          api.listReportRuns(reportId, { limit: 5 }),
          api.generateStatus(reportId),
        ]);
        if (cancelled) return;
        setPipelineStatus(r.status);
        setReport((prev) => (prev ? { ...prev, status: r.status } : prev));
        setCancelRequested(snap.cancel_requested);
        const finished = runs.find((run) => run.status === "ok" || run.status === "skipped");
        setLatestFinishedRun(finished ?? null);

        if (!snap.active) {
          const full = await api.getReport(reportId);
          if (cancelled) return;
          setReport(normalizeReport(full));
          setPipelineStatus(full.status);
          setGenerating(false);
          setBusy(false);
          setCancelRequested(false);
          if (full.status === "error") {
            await loadLastErrorRun(full.id);
          } else if (full.status === "cancelled") {
            setError(null);
            setLastErrorRun(null);
          } else {
            setLastErrorRun(null);
            setStyleNotesStale(false);
            await refreshStyleStale(full.id);
          }
        }
      } catch {
        /* keep last known progress while generate continues */
      }
    }

    void pollProgress();
    const timer = window.setInterval(() => void pollProgress(), 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [generating, reportId]);

  async function save(patch: Record<string, unknown>) {
    if (!report) return;
    try {
    const updated = await api.updateReport(report.id, { ...patch, version: report.version });
    setReport(normalizeReport(updated));
    const touchesExamples =
      "brief" in patch ||
      "title" in patch ||
      "file_ids" in patch ||
      "query_ids" in patch ||
      "document_ids" in patch ||
      "example_file_ids" in patch ||
      "use_all_examples" in patch;
    if (touchesExamples) {
      await refreshStyleStale(updated.id);
    }
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  function toggleId(list: number[], value: number): number[] {
    return list.includes(value) ? list.filter((x) => x !== value) : [...list, value];
  }

  const contextFiles = useMemo(
    () => files.filter((f) => f.role === "context" || f.role === "both"),
    [files],
  );
  const resultsQueries = useMemo(
    () => queries.filter((q) => q.purpose === "results" || q.purpose === "both"),
    [queries],
  );

  const exampleOptions: ExampleOption[] = useMemo(() => {
    const fromDocs: ExampleOption[] = documents
      .filter((d) => d.role === "example" || d.role === "both")
      .map((d) => ({
        key: `doc-${d.id}`,
        kind: "document" as const,
        id: d.id,
        label: d.title,
        meta: d.filename ? `library · ${d.filename}` : "library",
      }));
    // Prefer library over upload when the same .docx/.md was mirrored on upload.
    const libraryNames = new Set(
      documents
        .filter((d) => d.role === "example" || d.role === "both")
        .map((d) => (d.filename || "").toLowerCase())
        .filter(Boolean),
    );
    const fromFiles: ExampleOption[] = files
      .filter((f) => f.role === "example" || f.role === "both")
      .filter((f) => !libraryNames.has(f.original_name.toLowerCase()))
      .map((f) => ({
        key: `file-${f.id}`,
        kind: "file" as const,
        id: f.id,
        label: f.original_name,
        meta: `upload · ${f.role}`,
      }));
    return [...fromDocs, ...fromFiles];
  }, [files, documents]);

  const themeOptions: ThemeOption[] = useMemo(() => {
    const libraryDocx = documents.filter((d) => Boolean(d.has_theme_docx));
    const fromDocs: ThemeOption[] = libraryDocx.map((d) => ({
      key: `doc-${d.id}`,
      kind: "document" as const,
      id: d.id,
      label: d.title,
      meta: d.filename ? `library · ${d.filename}` : "library · docx",
    }));
    const libraryNames = new Set(
      libraryDocx.map((d) => (d.filename || "").toLowerCase()).filter(Boolean),
    );
    const fromFiles: ThemeOption[] = files
      .filter((f) => f.original_name.toLowerCase().endsWith(".docx"))
      .filter((f) => !libraryNames.has(f.original_name.toLowerCase()))
      .map((f) => ({
        key: `file-${f.id}`,
        kind: "file" as const,
        id: f.id,
        label: f.original_name,
        meta: `upload · ${f.role}`,
      }));
    return [...fromDocs, ...fromFiles];
  }, [files, documents]);

  const filteredExamples = useMemo(() => {
    const q = exampleSearch.trim().toLowerCase();
    if (!q) return exampleOptions;
    return exampleOptions.filter(
      (o) =>
        o.label.toLowerCase().includes(q) ||
        o.meta.toLowerCase().includes(q),
    );
  }, [exampleOptions, exampleSearch]);

  const filteredThemes = useMemo(() => {
    const q = themeSearch.trim().toLowerCase();
    if (!q) return themeOptions;
    return themeOptions.filter(
      (o) =>
        o.label.toLowerCase().includes(q) ||
        o.meta.toLowerCase().includes(q),
    );
  }, [themeOptions, themeSearch]);

  const selectedExampleChips = useMemo(() => {
    if (!report) return [];
    const chips: ExampleOption[] = [];
    for (const id of report.example_file_ids) {
      const opt = exampleOptions.find((o) => o.kind === "file" && o.id === id);
      if (opt) chips.push(opt);
    }
    for (const id of report.document_ids) {
      const opt = exampleOptions.find((o) => o.kind === "document" && o.id === id);
      if (opt) chips.push(opt);
    }
    return chips;
  }, [report, exampleOptions]);

  const previewHtml = useMemo(
    () => markdownToHtml(report?.body_md || ""),
    [report?.body_md],
  );

  const theme = report?.theme ?? EMPTY_THEME;

  function llmLooksDown(): boolean {
    return llmHealth === "unreachable" || llmHealth === "empty";
  }

  function confirmGenerateDespiteLlm(stage: string): boolean {
    if (!llmLooksDown()) return true;
    if (stage !== "full") return true;
    const reason =
      llmHealth === "empty"
        ? "The configured LLM lists no models."
        : "The configured LLM endpoint looks unreachable.";
    return window.confirm(
      `${reason} Full generate will likely fail and may take a while. Continue anyway?`,
    );
  }

  async function generate(stage: string) {
    if (!report) return;
    if (!confirmGenerateDespiteLlm(stage)) return;
    setBusy(true);
    setGenerating(true);
    setPipelineStatus("queued");
    setLatestFinishedRun(null);
    setCancelRequested(false);
    setError(null);
    setLastErrorRun(null);
    try {
      await save({
        title: report.title,
        brief: report.brief,
        file_ids: report.file_ids,
        query_ids: report.query_ids,
        document_ids: report.document_ids,
        example_file_ids: report.example_file_ids,
        use_all_examples: report.use_all_examples,
        llm_profile_id: report.llm_profile_id,
        body_md: report.body_md,
        outline_md: report.outline_md,
      });
      const started = await api.generate(report.id, stage, true);
      setReport(normalizeReport(started));
      setPipelineStatus(started.status);
      if (stage === "outline") setTab("outline");
      else if (stage === "critique") setTab("critique");
      else if (stage === "style_notes") setTab("style");
      else setTab("body");
      // Completion is handled by the generate-status poller.
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      setGenerating(false);
      setBusy(false);
      setCancelRequested(false);
      try {
        const refreshed = await api.getReport(report.id);
        setReport(normalizeReport(refreshed));
        await loadLastErrorRun(report.id);
      } catch {
        /* keep request error message */
      }
    }
  }

  async function cancelGenerate() {
    if (!report || !generating) return;
    setCancelRequested(true);
    setError(null);
    try {
      await api.cancelGenerate(report.id);
    } catch (e) {
      setCancelRequested(false);
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function scrubExamplePhrasing() {
    if (!report || !(report.body_md || "").trim()) return;
    setBusy(true);
    setError(null);
    try {
      await save({ body_md: report.body_md, outline_md: report.outline_md });
      const updated = await api.scrubBleed(report.id, report.version);
      setReport(normalizeReport(updated));
      setTab("body");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function runCheck() {
    if (!report) return;
    setChecking(true);
    setBusy(true);
    setError(null);
    try {
      await save({
        title: report.title,
        brief: report.brief,
        body_md: report.body_md,
        outline_md: report.outline_md,
        file_ids: report.file_ids,
        query_ids: report.query_ids,
        document_ids: report.document_ids,
        example_file_ids: report.example_file_ids,
        use_all_examples: report.use_all_examples,
        llm_profile_id: report.llm_profile_id,
      });
      const result = await api.checkReport(report.id);
      setCheckResult(result);
      setTab("check");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setChecking(false);
      setBusy(false);
    }
  }

  async function markDone() {
    if (!report) return;
    setBusy(true);
    setError(null);
    try {
      await save({ body_md: report.body_md, title: report.title });
      const result = await api.markDone(report.id);
      setReport(normalizeReport(result.report));
      setDocuments(await api.listDocuments());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function importTheme(opt: ThemeOption) {
    if (!report) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.importTheme(report.id, opt.kind, opt.id, report.version);
      setReport(normalizeReport(updated));
      setThemeSearch("");
      setThemePickerOpen(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function clearTheme() {
    if (!report) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.clearTheme(report.id, report.version);
      setReport(normalizeReport(updated));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  function addExample(opt: ExampleOption) {
    if (!report) return;
    if (opt.kind === "file") {
      if (report.example_file_ids.includes(opt.id)) return;
      const example_file_ids = [...report.example_file_ids, opt.id];
      setReport({ ...report, example_file_ids });
      void save({ example_file_ids });
    } else {
      if (report.document_ids.includes(opt.id)) return;
      const document_ids = [...report.document_ids, opt.id];
      setReport({ ...report, document_ids });
      void save({ document_ids });
    }
    setExampleSearch("");
    setPickerOpen(false);
  }

  function removeExample(opt: ExampleOption) {
    if (!report) return;
    if (opt.kind === "file") {
      const example_file_ids = report.example_file_ids.filter((x) => x !== opt.id);
      setReport({ ...report, example_file_ids });
      void save({ example_file_ids });
    } else {
      const document_ids = report.document_ids.filter((x) => x !== opt.id);
      setReport({ ...report, document_ids });
      void save({ document_ids });
    }
  }

  function runFormat(action: MdAction) {
    if (!report) return;
    const el = bodyRef.current;
    const start = el?.selectionStart ?? report.body_md.length;
    const end = el?.selectionEnd ?? start;
    const next = applyMarkdownAction(report.body_md, start, end, action);
    setReport({ ...report, body_md: next.value });
    requestAnimationFrame(() => {
      const ta = bodyRef.current;
      if (!ta) return;
      ta.focus();
      ta.setSelectionRange(next.start, next.end);
    });
  }

  if (!report) {
    return <p className="empty">{error || "Loading…"}</p>;
  }

  const allExampleCount = exampleOptions.length;
  const showEditor = bodyView === "edit" || bodyView === "split";
  const showPreview = previewOpen && (bodyView === "preview" || bodyView === "split");
  const themed = themeIsSet(theme);
  const showHeaderChrome = Boolean(theme.header_text || theme.header_logo);
  const showFooterChrome = Boolean(theme.footer_text || theme.footer_logo);
  const previewPanelStyle: CSSProperties = {
    ["--preview-body-font" as string]: cssFontStack(
      theme.body_font,
      "var(--font-display)",
    ),
    ["--preview-heading-font" as string]: cssFontStack(
      theme.heading_font || theme.body_font,
      "var(--font-ui)",
    ),
    ["--preview-body-size" as string]: theme.body_size_pt
      ? `${theme.body_size_pt}pt`
      : "1.02rem",
    ["--preview-heading-size" as string]: theme.heading_size_pt
      ? `${theme.heading_size_pt}pt`
      : "1.2rem",
    ["--preview-title-size" as string]: theme.title_size_pt
      ? `${theme.title_size_pt}pt`
      : "1.45rem",
    ...(themed
      ? {
          ["--preview-pad" as string]: `${marginRem(theme.margin_top_in, 1)} ${marginRem(theme.margin_right_in, 1)} ${marginRem(theme.margin_bottom_in, 1)} ${marginRem(theme.margin_left_in, 1)}`,
        }
      : {}),
  };

  return (
    <>
      <div className="page-head">
        <div>
          <p style={{ margin: 0 }}>
            <Link to="/">← Reports</Link>
          </p>
          <h1 style={{ marginTop: "0.4rem" }}>
            <input
              value={report.title}
              onChange={(e) => setReport({ ...report, title: e.target.value })}
              onBlur={() => void save({ title: report.title })}
              style={{
                font: "inherit",
                border: "none",
                background: "transparent",
                width: "100%",
                padding: 0,
              }}
            />
          </h1>
          <p className="status-line">
            Status:{" "}
            <span className={`status ${pipelineStatus ?? report.status}`}>
              {pipelineStatus ?? report.status}
            </span>
            {generating ? (
              <span className="pipeline-progress" role="status" aria-live="polite">
                {cancelRequested
                  ? " · cancelling…"
                  : stageProgressLabel(pipelineStatus ?? report.status)}
                {!cancelRequested && latestFinishedRun
                  ? ` · finished ${runStageLabel(latestFinishedRun.stage)}`
                  : ""}
              </span>
            ) : busy ? (
              " · working…"
            ) : null}
          </p>
        </div>
        <div className="row export-row">
          <button
            type="button"
            disabled={busy || report.editorial_status !== "approved"}
            onClick={() => void markDone()}
            title="Archives the approved revision into the document library"
          >
            Publish approved revision
          </button>
          <a aria-disabled={! ["approved", "published"].includes(report.editorial_status)} onClick={e => { if (!["approved", "published"].includes(report.editorial_status)) { e.preventDefault(); setError("Approve this revision before exporting."); } }} className="btn secondary" href={`/api/reports/${report.id}/export.md`}>
            Export Markdown
          </a>
          <a aria-disabled={! ["approved", "published"].includes(report.editorial_status)} onClick={e => { if (!["approved", "published"].includes(report.editorial_status)) { e.preventDefault(); setError("Approve this revision before exporting."); } }} className="btn secondary" href={`/api/reports/${report.id}/export.html`}>
            Export HTML
          </a>
          <a aria-disabled={! ["approved", "published"].includes(report.editorial_status)} onClick={e => { if (!["approved", "published"].includes(report.editorial_status)) { e.preventDefault(); setError("Approve this revision before exporting."); } }} className="btn secondary" href={`/api/reports/${report.id}/export.docx`}>
            Export Word (.docx)
          </a>
        </div>
      </div>

      <EditorialPanel report={report} onChange={r => setReport(normalizeReport(r))} />

      {(error || lastErrorRun || report.status === "error") && (
        <div className="error-banner" role="alert">
          <strong>Generation failed</strong>
          {lastErrorRun ? (
            <>
              <div className="error-banner-meta">
                Stage: <code>{lastErrorRun.stage}</code>
                {lastErrorRun.created_at
                  ? ` · ${new Date(lastErrorRun.created_at).toLocaleString()}`
                  : ""}
              </div>
              {lastErrorRun.log_text.trim() ? (
                <pre className="error-banner-log">{lastErrorRun.log_text.trim()}</pre>
              ) : error ? (
                <p className="error-banner-fallback">{error}</p>
              ) : (
                <p className="error-banner-fallback">
                  Pipeline stopped with status <code>error</code>, but no log was recorded.
                </p>
              )}
            </>
          ) : error ? (
            <p className="error-banner-fallback">{error}</p>
          ) : (
            <p className="error-banner-fallback">
              This report is in <code>error</code> status. Re-run generate after fixing the LLM
              endpoint or inputs.
            </p>
          )}
        </div>
      )}

      {(llmLooksDown() || llmHealth === "blocked") && (
        <div className="warn-banner" role="status">
          <strong>
            {llmHealth === "empty"
              ? "No LLM models listed"
              : llmHealth === "blocked"
                ? "Model health check blocked"
                : "LLM endpoint unreachable"}
          </strong>
          <p className="warn-banner-detail">
            {llmHealthDetail ||
              "Fix the endpoint under LLM & settings before running Full generate."}{" "}
            <Link to="/settings">Open LLM &amp; settings</Link>
            {" · "}
            <button
              type="button"
              className="linkish"
              disabled={llmHealth === "checking"}
              onClick={() => void checkLlm(report.llm_profile_id)}
            >
              Recheck
            </button>
          </p>
        </div>
      )}

      {styleNotesStale && (
        <div className="warn-banner" role="status">
          <strong>Style notes out of date</strong>
          <p className="warn-banner-detail">
            Examples (or ranking) changed since these notes were extracted. Re-run{" "}
            <strong>Style notes</strong> or Full generate before drafting.
          </p>
        </div>
      )}

      {llmHealth === "checking" && (
        <p className="empty llm-check-hint">Checking LLM endpoint…</p>
      )}

      <div className="editor-layout">
        <aside className="editor-controls" aria-label="Report setup">
          <div className="panel panel-setup">
            <h2>1 · Brief</h2>
            <p className="field-hint">Audience, scope, and the questions this report must answer.</p>
            <textarea
              value={report.brief}
              onChange={(e) => setReport({ ...report, brief: e.target.value })}
              onBlur={() => void save({ brief: report.brief })}
              placeholder="What should this report cover? Which results matter?"
            />
          </div>

          <div className="panel panel-setup">
            <h2>2 · LLM profile</h2>
            <p className="field-hint">Local endpoint used for generate and Check.</p>
            <select
              value={report.llm_profile_id ?? ""}
              onChange={(e) => {
                const v = e.target.value ? Number(e.target.value) : null;
                setReport({ ...report, llm_profile_id: v });
                void save({ llm_profile_id: v });
              }}
            >
              <option value="">Default (.env endpoint)</option>
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} · {p.model}
                </option>
              ))}
            </select>
            {llmHealth === "ok" && llmHealthDetail && (
              <p className="empty" style={{ paddingTop: "0.5rem", marginBottom: 0 }}>
                {llmHealthDetail}
              </p>
            )}
          </div>

          <div className="panel">
            <h2>3 · Examples (style)</h2>
            <p className="field-hint">
              House style from <Link to="/sources">Sources</Link> — voice and section patterns,
              not facts to copy.
            </p>
            <label className="toggle-row">
              <input
                type="checkbox"
                checked={report.use_all_examples}
                onChange={(e) => {
                  const use_all_examples = e.target.checked;
                  setReport({ ...report, use_all_examples });
                  void save({ use_all_examples });
                }}
              />
              <span>
                Use all example files &amp; library reports
                <small>
                  {allExampleCount === 0
                    ? " — none tagged as examples yet"
                    : ` — ${allExampleCount} available`}
                </small>
              </span>
            </label>

            {!report.use_all_examples && (
              <div className="example-picker" ref={pickerRef}>
                <p className="field-hint">Search and add specific reports or example files.</p>
                <div className="search-select">
                  <input
                    type="search"
                    placeholder="Search examples…"
                    value={exampleSearch}
                    onChange={(e) => {
                      setExampleSearch(e.target.value);
                      setPickerOpen(true);
                    }}
                    onFocus={() => setPickerOpen(true)}
                  />
                  {pickerOpen && (
                    <ul className="search-select-menu">
                      {filteredExamples.length === 0 ? (
                        <li className="empty-option">No matches</li>
                      ) : (
                        filteredExamples.map((opt) => {
                          const selected =
                            opt.kind === "file"
                              ? report.example_file_ids.includes(opt.id)
                              : report.document_ids.includes(opt.id);
                          return (
                            <li key={opt.key}>
                              <button
                                type="button"
                                disabled={selected}
                                onClick={() => addExample(opt)}
                              >
                                <span>{opt.label}</span>
                                <small>{selected ? "added" : opt.meta}</small>
                              </button>
                            </li>
                          );
                        })
                      )}
                    </ul>
                  )}
                </div>
                {selectedExampleChips.length > 0 ? (
                  <div className="chip-row">
                    {selectedExampleChips.map((opt) => (
                      <span className="chip removable" key={opt.key}>
                        {opt.label}
                        <button type="button" aria-label="Remove" onClick={() => removeExample(opt)}>
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="empty">No specific examples selected.</p>
                )}
              </div>
            )}
            {report.use_all_examples && allExampleCount === 0 && (
              <p className="empty">
                Tag uploads as example under <Link to="/sources">Sources</Link>, or mark a report
                done to add it to the library.
              </p>
            )}
          </div>

          <div className="panel">
            <h2>4 · Context &amp; results (facts)</h2>
            <p className="field-hint">
              Attach uploads and queries from <Link to="/sources">Sources</Link> that supply
              numbers and notes for this draft.
            </p>

            <h3 className="subhead">Context files</h3>
            {contextFiles.length === 0 ? (
              <p className="empty">
                No context uploads. Add them under <Link to="/sources">Sources</Link>.
              </p>
            ) : (
              <div className="check-list">
                {contextFiles.map((f) => (
                  <label key={f.id}>
                    <input
                      type="checkbox"
                      checked={report.file_ids.includes(f.id)}
                      onChange={() => {
                        const file_ids = toggleId(report.file_ids, f.id);
                        setReport({ ...report, file_ids });
                        void save({ file_ids });
                      }}
                    />
                    <span>
                      {f.original_name} <span className="chip">{f.role}</span>
                    </span>
                  </label>
                ))}
              </div>
            )}

            <h3 className="subhead">Results queries</h3>
            {resultsQueries.length === 0 ? (
              <p className="empty">
                No results queries. Configure under <Link to="/sources">Sources</Link>.
              </p>
            ) : (
              <div className="check-list">
                {resultsQueries.map((q) => (
                  <label key={q.id}>
                    <input
                      type="checkbox"
                      checked={report.query_ids.includes(q.id)}
                      onChange={() => {
                        const query_ids = toggleId(report.query_ids, q.id);
                        setReport({ ...report, query_ids });
                        void save({ query_ids });
                      }}
                    />
                    <span>
                      {q.name} <span className="chip">{q.purpose}</span>
                    </span>
                  </label>
                ))}
              </div>
            )}
          </div>

          <div className="panel">
            <h2>5 · Visual theme</h2>
            <p className="field-hint">
              Optional fonts, margins, and header/footer from a <code>.docx</code>. Preview mirrors
              chrome; Word/HTML export are the fidelity target.
            </p>
            <div className="example-picker" ref={themePickerRef}>
              <div className="search-select">
                <input
                  type="search"
                  placeholder="Import theme from…"
                  value={themeSearch}
                  onChange={(e) => {
                    setThemeSearch(e.target.value);
                    setThemePickerOpen(true);
                  }}
                  onFocus={() => setThemePickerOpen(true)}
                />
                {themePickerOpen && (
                  <ul className="search-select-menu">
                    {filteredThemes.length === 0 ? (
                      <li className="empty-option">
                        No .docx sources — upload a .docx under Sources
                      </li>
                    ) : (
                      filteredThemes.map((opt) => (
                        <li key={opt.key}>
                          <button type="button" disabled={busy} onClick={() => void importTheme(opt)}>
                            <span>{opt.label}</span>
                            <small>{opt.meta}</small>
                          </button>
                        </li>
                      ))
                    )}
                  </ul>
                )}
              </div>
            </div>
            {themeIsSet(theme) ? (
              <div className="theme-summary">
                <p className="field-hint" style={{ marginBottom: "0.4rem" }}>
                  Active: <strong>{theme.source_label || "custom"}</strong>
                  {theme.heading_font || theme.body_font
                    ? ` · ${[theme.heading_font, theme.body_font].filter(Boolean).join(" / ")}`
                    : ""}
                </p>
                {(theme.header_text || theme.footer_text) && (
                  <p className="empty" style={{ paddingTop: 0 }}>
                    {theme.header_text ? `Header: ${theme.header_text}` : ""}
                    {theme.header_text && theme.footer_text ? " · " : ""}
                    {theme.footer_text ? `Footer: ${theme.footer_text}` : ""}
                  </p>
                )}
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => void clearTheme()}
                >
                  Clear theme
                </button>
              </div>
            ) : (
              <p className="empty">No visual theme applied yet.</p>
            )}
          </div>

          <div className="panel panel-actions">
            <h2>6 · Generate &amp; check</h2>
            <p className="field-hint">
              Next: <strong>Full generate</strong> for a new draft, or <strong>Check</strong> to
              validate the current draft against facts and style.
            </p>
            {generating && (
              <p className="pipeline-progress-banner" role="status" aria-live="polite">
                {cancelRequested
                  ? "Cancel requested — stopping the in-flight LLM call…"
                  : stageProgressLabel(pipelineStatus ?? report.status)}
                {!cancelRequested &&
                  (latestFinishedRun
                    ? ` · last finished: ${runStageLabel(latestFinishedRun.stage)}`
                    : " · starting…")}
              </p>
            )}
            <div className="row action-primary">
              <button
                type="button"
                disabled={busy}
                title={
                  llmLooksDown()
                    ? "LLM looks unavailable — you will be asked to confirm"
                    : undefined
                }
                onClick={() => void generate("full")}
              >
                Full generate
              </button>
              <button
                type="button"
                disabled={busy || generating || checking}
                title="Validate facts and style on the current draft (works without LLM for machine checks)"
                onClick={() => void runCheck()}
              >
                {checking ? "Checking…" : "Check"}
              </button>
              {generating ? (
                <button
                  type="button"
                  className="secondary"
                  disabled={cancelRequested}
                  onClick={() => void cancelGenerate()}
                  title="Stops generation ASAP, including an in-flight LLM request"
                >
                  {cancelRequested ? "Cancelling…" : "Cancel"}
                </button>
              ) : null}
            </div>
            <p className="subhead stage-label">Single stages</p>
            <div className="row action-secondary">
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void generate("style_notes")}
              >
                Style notes
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void generate("outline")}
              >
                Outline
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void generate("draft")}
              >
                Draft
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void generate("critique")}
              >
                Critique
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void generate("revise")}
              >
                Revise
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy || generating || !(report.body_md || "").trim()}
                title="Remove example-only phrasing from the current draft without regenerating"
                onClick={() => void scrubExamplePhrasing()}
              >
                Scrub bleed
              </button>
            </div>
            <p className="empty pipeline-help">
              Full = style notes → outline → draft → critique → revise. Check always runs machine
              checks (metrics, Outlook grounding, bleed hints); LLM deepens the review when
              reachable.
            </p>
          </div>

          <div className="panel mark-done-help">
            <h2>Finish</h2>
            <p className="field-hint">
              <strong>Mark done</strong> (top right) archives the draft into the library as an
              example. Export Markdown / HTML / Word when ready. Legacy <code>.doc</code> is not
              supported.
            </p>
          </div>
        </aside>

        <div className="panel draft-panel">
          <div className="draft-toolbar">
            <div className="row tab-row">
              <button
                type="button"
                className={tab === "body" ? "" : "secondary"}
                onClick={() => setTab("body")}
              >
                Draft
              </button>
              <button
                type="button"
                className={tab === "outline" ? "" : "secondary"}
                onClick={() => setTab("outline")}
              >
                Outline
              </button>
              <button
                type="button"
                className={tab === "style" ? "" : "secondary"}
                onClick={() => setTab("style")}
              >
                Style notes
              </button>
              <button
                type="button"
                className={tab === "critique" ? "" : "secondary"}
                onClick={() => setTab("critique")}
              >
                Critique
              </button>
              <button
                type="button"
                className={tab === "check" ? "" : "secondary"}
                onClick={() => setTab("check")}
              >
                Check
                {checkResult && !checkResult.ok ? (
                  <span className="tab-badge">!</span>
                ) : null}
              </button>
            </div>
            {tab === "body" && (
              <div className="row view-row">
                <button
                  type="button"
                  className={bodyView === "split" ? "" : "secondary"}
                  onClick={() => {
                    setBodyView("split");
                    setPreviewOpen(true);
                  }}
                >
                  Split
                </button>
                <button
                  type="button"
                  className={bodyView === "edit" ? "" : "secondary"}
                  onClick={() => setBodyView("edit")}
                >
                  Edit
                </button>
                <button
                  type="button"
                  className={bodyView === "preview" ? "" : "secondary"}
                  onClick={() => {
                    setBodyView("preview");
                    setPreviewOpen(true);
                  }}
                >
                  Preview
                </button>
                {bodyView === "split" && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setPreviewOpen((v) => !v)}
                  >
                    {previewOpen ? "Collapse preview" : "Show preview"}
                  </button>
                )}
              </div>
            )}
          </div>

          {checkResult && tab !== "check" && (
            <div
              className={`check-summary-bar ${checkResult.ok ? "is-ok" : "is-issues"}`}
              role="status"
            >
              <div>
                <strong>{checkResult.ok ? "Last check passed" : "Last check found issues"}</strong>
                <span>
                  {" "}
                  · {checkResult.issues.filter((i) => i.severity === "error").length} errors,{" "}
                  {checkResult.issues.filter((i) => i.severity === "warning").length} warnings
                  {checkResult.llm_used ? " · LLM reviewed" : " · machine only"}
                </span>
              </div>
              <button type="button" className="secondary" onClick={() => setTab("check")}>
                View Check
              </button>
            </div>
          )}

          {tab === "body" && showEditor && (
            <div className="md-format-bar" role="toolbar" aria-label="Markdown formatting">
              {FORMAT_ACTIONS.map((item) => (
                <button
                  key={item.action}
                  type="button"
                  className={`secondary format-btn format-${item.action}`}
                  title={item.title}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => runFormat(item.action)}
                >
                  {item.label}
                </button>
              ))}
              <span className="pane-hint format-hint">Inserts Markdown around the selection</span>
            </div>
          )}

          {tab === "body" && (
            <div
              className={[
                "draft-workspace",
                showPreview && showEditor ? "is-split" : "",
                showEditor && !showPreview ? "is-edit-only" : "",
                showPreview && !showEditor ? "is-preview-only" : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              {showEditor && (
                <div className="draft-editor-pane">
                  <div className="pane-label-row">
                    <label className="pane-label" htmlFor="draft-body">
                      Editable Markdown
                    </label>
                    <span className="pane-hint">Drag the corner to resize</span>
                  </div>
                  <div
                    className="editor-panel resizable-pane"
                    title="Drag the bottom-right corner to resize"
                  >
                    <textarea
                      id="draft-body"
                      ref={bodyRef}
                      className="report-body"
                      value={report.body_md}
                      onChange={(e) => setReport({ ...report, body_md: e.target.value })}
                      onBlur={() => void save({ body_md: report.body_md })}
                      placeholder="Generated report appears here. Edit freely in Markdown."
                    />
                    <div className="resize-grip" aria-hidden="true" />
                  </div>
                </div>
              )}
              {showPreview && (
                <div className="preview-shell">
                  <div className="pane-label-row">
                    <span className="pane-label">Live preview</span>
                    <span className="pane-hint">Drag the corner to resize</span>
                  </div>
                  <div
                    className="preview-panel resizable-pane"
                    title="Drag the bottom-right corner to resize"
                    style={previewPanelStyle}
                  >
                    {showHeaderChrome && (
                      <div className="preview-chrome preview-chrome-header">
                        {theme.header_logo && (
                          <img
                            src={`/api/reports/${report.id}/theme/assets/${theme.header_logo}`}
                            alt=""
                            className="preview-logo"
                          />
                        )}
                        {theme.header_text && <span>{theme.header_text}</span>}
                      </div>
                    )}
                    <div
                      className="md-preview"
                      dangerouslySetInnerHTML={{ __html: previewHtml }}
                    />
                    {showFooterChrome && (
                      <div className="preview-chrome preview-chrome-footer">
                        {theme.footer_logo && (
                          <img
                            src={`/api/reports/${report.id}/theme/assets/${theme.footer_logo}`}
                            alt=""
                            className="preview-logo"
                          />
                        )}
                        {theme.footer_text && <span>{theme.footer_text}</span>}
                      </div>
                    )}
                    {themed && theme.source_label && (
                      <p className="preview-theme-source">Theme: {theme.source_label}</p>
                    )}
                    <div className="resize-grip" aria-hidden="true" />
                  </div>
                </div>
              )}
            </div>
          )}

          {tab === "outline" && (
            <>
              <p className="field-hint">Structure from the outline stage — editable.</p>
              <textarea
                className="report-body draft-tab-body"
                value={report.outline_md}
                onChange={(e) => setReport({ ...report, outline_md: e.target.value })}
                onBlur={() => void save({ outline_md: report.outline_md })}
                placeholder="Outline stage output"
              />
            </>
          )}
          {tab === "style" && (
            <>
              <p className="field-hint">
                Formulation signals from examples (cached per example set). Re-run Style notes
                after the example set changes.
              </p>
              {styleNotesStale && (
                <p className="field-hint" style={{ color: "var(--warn)" }}>
                  These notes no longer match the current examples fingerprint.
                </p>
              )}
              <textarea
                className="report-body draft-tab-body"
                value={report.style_notes_md || ""}
                readOnly
                placeholder="No style notes yet — attach examples and run Style notes."
              />
            </>
          )}
          {tab === "critique" && (
            <>
              <p className="field-hint">Model critique from the Critique stage — read-only.</p>
              <textarea
                className="report-body draft-tab-body"
                value={report.critique_md}
                readOnly
                placeholder="Critique stage output"
              />
            </>
          )}
          {tab === "check" && (
            <div className="check-panel">
              <div className="check-panel-head">
                <div>
                  <h3 className="check-panel-title">Validation results</h3>
                  <p className="field-hint" style={{ marginBottom: 0 }}>
                    Facts vs attached results/brief; style vs style notes. Machine checks always
                    run; LLM adds a deeper pass when available.
                  </p>
                </div>
                <button
                  type="button"
                  disabled={busy || generating || checking}
                  onClick={() => void runCheck()}
                >
                  {checking ? "Checking…" : "Re-run Check"}
                </button>
              </div>
              {!checkResult ? (
                <p className="empty">
                  No check yet. Click <strong>Check</strong> in Generate &amp; check (or above) to
                  validate the current draft.
                </p>
              ) : (
                <>
                  <div
                    className={`check-verdict ${checkResult.ok ? "is-ok" : "is-issues"}`}
                    role="status"
                  >
                    <strong>
                      {checkResult.ok
                        ? "No errors or warnings from machine checks"
                        : "Issues found"}
                    </strong>
                    <span>
                      {checkResult.llm_used
                        ? " · LLM review included"
                        : checkResult.llm_error
                          ? ` · LLM skipped: ${checkResult.llm_error}`
                          : " · machine checks only"}
                    </span>
                  </div>
                  {checkResult.issues.length > 0 ? (
                    <ul className="check-issue-list">
                      {checkResult.issues.map((issue, idx) => (
                        <li
                          key={`${issue.code}-${idx}`}
                          className={`check-issue severity-${issue.severity}`}
                        >
                          <span className="check-issue-meta">
                            <span className={`sev-pill sev-${issue.severity}`}>
                              {issue.severity}
                            </span>
                            <span className="check-cat">{issue.category}</span>
                          </span>
                          <span className="check-issue-msg">{issue.message}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="empty">Machine checks found nothing to flag.</p>
                  )}
                  {checkResult.llm_md.trim() ? (
                    <div className="check-llm-block">
                      <h4 className="subhead">LLM review</h4>
                      <pre className="check-llm-md">{checkResult.llm_md.trim()}</pre>
                    </div>
                  ) : null}
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
