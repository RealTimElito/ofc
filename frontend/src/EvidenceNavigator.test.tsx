import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import EvidenceNavigator from "./EvidenceNavigator";

const history = [
  { id: 47, number: 7, digest: "revision-47", author_id: 2 },
  { id: 46, number: 6, digest: "revision-46", author_id: 2 },
];
const source = {
  citation: "S3", kind: "query", source_id: 8, locator: "row:3",
  text: 'metric=defects; value=12; note=<img src=x onerror="alert(1)">',
  columns: ["metric", "value", "period", "missing"], values: { metric: "defects", value: 12, period: "Q2", missing: null },
  context: [{ citation: "S2", locator: "row:2", text: "Actual neighboring row" }], score: null,
};
function evidence(id = 47, mode = "direct", candidates: unknown[] = []) {
  return {
    contract_version: 1, report_id: 12, revision: { id, number: id - 40, digest: `revision-${id}` },
    snapshot_digest: `snapshot-${id}`, body_md: `Frozen ${id}: Defects fell to 12 in Q2. [S3] Unsupported assertion remains. <script>alert(1)</script>`,
    validation: { ok: false, issues: [{ message: "Unsupported assertion requires review" }], checks_run: ["citations"], limitations: ["Qualitative claims require human review"] },
    mode, hybrid_available: false, unavailable_reason: "Hybrid is disabled", candidates,
  };
}
function response(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}
function mockFetch(override?: (path: string, init?: RequestInit) => Promise<Response> | undefined) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const path = String(input);
    const custom = override?.(path, init); if (custom) return custom;
    if (path.endsWith("/revisions")) return response(history);
    const id = Number(path.match(/revisions\/(\d+)/)?.[1] || 47);
    if (path.includes("?citation=")) return response(evidence(id, "direct", [source]));
    if (path.endsWith("/search")) return response(evidence(id, "keyword", [{ ...source, score: 0.8 }]));
    return response(evidence(id));
  });
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(res => { resolve = res; });
  return { promise, resolve };
}
async function open() {
  render(<EvidenceNavigator reportId={12} currentRevisionId={47} />);
  await screen.findByRole("button", { name: "Open citation [S3]" });
}
function search(query = "defects Q2") {
  fireEvent.change(screen.getByLabelText("Claim to find in frozen evidence"), { target: { value: query } });
  fireEvent.click(screen.getByRole("button", { name: "Find candidate passages" }));
}
beforeEach(() => { Element.prototype.scrollIntoView = vi.fn(); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("opens an exact citation as plain text with structured SQL values and real adjacent context", async () => {
  const fetch = mockFetch(); await open();
  expect(screen.getByLabelText("Frozen revision text").textContent).toContain("Unsupported assertion remains.");
  expect(document.querySelector("script, img")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Open citation [S3]" }));
  await screen.findByRole("heading", { name: "Exact cited evidence" });
  expect(fetch.mock.calls.some(([url]) => String(url) === "/api/reports/12/revisions/47/evidence?citation=S3")).toBe(true);
  const table = screen.getByRole("table", { name: "Frozen SQL row values" });
  expect(within(table).getByRole("cell", { name: "12" })).toBeTruthy();
  expect(within(table).getByRole("cell", { name: "null" })).toBeTruthy();
  expect(screen.getByText("query:8 · row:3 · revision 7")).toBeTruthy();
  expect(screen.getByText("Actual neighboring row")).toBeTruthy();
  expect(document.querySelector("script, img")).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Exact cited evidence" }));
});

it("labels ranked candidates, sends CSRF, and reauthorizes opening the exact source", async () => {
  document.cookie = "ofc_csrf=synthetic-csrf";
  const fetch = mockFetch(); await open(); search();
  await screen.findByRole("heading", { name: "Candidate passage [S3]" });
  expect(screen.getByText(/not a confidence or approval score/)).toBeTruthy();
  const request = fetch.mock.calls.find(([url]) => String(url).endsWith("/search"));
  expect(JSON.parse(String(request?.[1]?.body))).toEqual({ query: "defects Q2", mode: "keyword" });
  expect(new Headers(request?.[1]?.headers).get("X-CSRF-Token")).toBe("synthetic-csrf");
  fireEvent.click(screen.getByRole("button", { name: "Open exact citation [S3]" }));
  await screen.findByRole("heading", { name: "Exact cited evidence" });
  expect(screen.queryByText(/Ranking score/)).toBeNull();
  expect(fetch.mock.calls.filter(([url]) => String(url).includes("?citation=S3"))).toHaveLength(1);
});

it("disables unavailable hybrid explicitly and leaves unsupported/no-match text intact", async () => {
  mockFetch(path => path.endsWith("/search") ? Promise.resolve(response(evidence(47, "keyword"))) : undefined);
  await open();
  expect((screen.getByRole("option", { name: "Hybrid (unavailable)" }) as HTMLOptionElement).disabled).toBe(true);
  expect(screen.getByText(/Hybrid unavailable: Hybrid is disabled/)).toBeTruthy();
  search("not in any passage");
  await screen.findByText(/No matching frozen evidence/);
  expect(screen.getByLabelText("Frozen revision text").textContent).toContain("Unsupported assertion remains.");
});

it("ignores a late result after selecting a different revision", async () => {
  const pending = deferred<Response>();
  mockFetch(path => path.includes("?citation=") ? pending.promise : undefined);
  await open();
  fireEvent.click(screen.getByRole("button", { name: "Open citation [S3]" }));
  fireEvent.change(screen.getByLabelText("Evidence revision"), { target: { value: "46" } });
  await waitFor(() => expect(screen.getByLabelText("Frozen revision text").textContent).toContain("Frozen 46:"));
  await act(async () => pending.resolve(response(evidence(47, "direct", [source]))));
  expect(screen.queryByRole("heading", { name: "Exact cited evidence" })).toBeNull();
  expect(screen.getByLabelText("Frozen revision text").textContent).not.toContain("Frozen 47:");
  expect(screen.getByRole("note").textContent).toContain("Approval controls above still apply to the current report revision");
});

it("ignores late metadata and search responses after report changes or unmount", async () => {
  const pending = deferred<Response>();
  mockFetch(path => path === "/api/reports/12/revisions/47/evidence" ? pending.promise :
    path.startsWith("/api/reports/13/") && !path.endsWith("/revisions") ? Promise.resolve(response({ ...evidence(46), report_id: 13 })) : undefined);
  const view = render(<EvidenceNavigator reportId={12} currentRevisionId={47} />);
  view.rerender(<EvidenceNavigator key="report13" reportId={13} currentRevisionId={46} />);
  await screen.findByLabelText("Frozen revision text");
  await act(async () => pending.resolve(response(evidence())));
  expect(screen.getByLabelText("Frozen revision text").textContent).toContain("Frozen 46:");
  view.unmount();
  expect(screen.queryByLabelText("Frozen revision text")).toBeNull();
});

it("invalidates an in-flight search when its claim changes", async () => {
  const pending = deferred<Response>();
  mockFetch(path => path.endsWith("/search") ? pending.promise : undefined);
  await open(); search();
  fireEvent.change(screen.getByLabelText("Claim to find in frozen evidence"), { target: { value: "another claim" } });
  await act(async () => pending.resolve(response(evidence(47, "keyword", [{ ...source, score: 1 }]))));
  expect(screen.queryByRole("heading", { name: "Candidate passage [S3]" })).toBeNull();
  expect((screen.getByLabelText("Claim to find in frozen evidence") as HTMLTextAreaElement).value).toBe("another claim");
});

it("clears old results and frozen text when access is revoked on a later open", async () => {
  mockFetch(path => path.includes("?citation=") ? Promise.resolve(response({ detail: "Snapshot source access was revoked; artifacts are withheld" }, 403)) : undefined);
  await open(); search();
  await screen.findByRole("heading", { name: "Candidate passage [S3]" });
  fireEvent.click(screen.getByRole("button", { name: "Open exact citation [S3]" }));
  await screen.findByRole("alert");
  expect(screen.queryByLabelText("Frozen revision text")).toBeNull();
  expect(screen.queryByRole("heading", { name: "Candidate passage [S3]" })).toBeNull();
  expect(screen.getByRole("button", { name: "Reload evidence" })).toBeTruthy();
});

it("rejects a response with a different snapshot digest", async () => {
  mockFetch(path => path.includes("?citation=") ? Promise.resolve(response({ ...evidence(47, "direct", [source]), snapshot_digest: "different" })) : undefined);
  await open(); fireEvent.click(screen.getByRole("button", { name: "Open citation [S3]" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Evidence identity changed");
  expect(screen.queryByLabelText("Frozen revision text")).toBeNull();
});

it("shows a missing citation error without ranked fallback", async () => {
  const fetch = mockFetch(path => path.includes("?citation=") ? Promise.resolve(response({ detail: "Citation not found" }, 404)) : undefined);
  await open(); fireEvent.click(screen.getByRole("button", { name: "Open citation [S3]" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Citation not found");
  expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/search"))).toBe(false);
});

it("reports hybrid becoming unavailable without silently switching mode", async () => {
  mockFetch(path => path.endsWith("/evidence") ? Promise.resolve(response({ ...evidence(), hybrid_available: true, unavailable_reason: null })) :
    path.endsWith("/search") ? Promise.resolve(response({ ...evidence(47, "unavailable"), unavailable_reason: "Verified encoder no longer available" })) : undefined);
  await open();
  fireEvent.change(screen.getByLabelText("Search mode"), { target: { value: "hybrid" } }); search();
  await screen.findByText(/Verified encoder no longer available/);
  expect((screen.getByLabelText("Search mode") as HTMLSelectElement).value).toBe("hybrid");
  expect(screen.getByRole("option", { name: "Keyword" })).toBeTruthy();
});

it("does not search without a frozen revision or selection from outside the frozen body", async () => {
  const fetch = mockFetch();
  const view = render(<EvidenceNavigator reportId={12} currentRevisionId={null} />);
  expect(screen.getByText(/No frozen revision/)).toBeTruthy(); expect(fetch).not.toHaveBeenCalled();
  view.unmount(); await open();
  fireEvent.click(screen.getByRole("button", { name: "Use selected claim" }));
  expect(screen.getByRole("status").textContent).toContain("Select text in the frozen revision");
  expect((screen.getByLabelText("Claim to find in frozen evidence") as HTMLTextAreaElement).value).toBe("");
});

 it("distinguishes a pending search from a completed empty result", async () => {
  const pending = deferred<Response>();
  mockFetch(path => path.endsWith("/search") ? pending.promise : undefined);
  await open(); search("absent");
  expect(screen.getByRole("status").textContent).toBe("Searching…");
  expect(screen.queryByText(/No matching frozen evidence/)).toBeNull();
  await act(async () => pending.resolve(response(evidence(47, "keyword"))));
  expect(screen.queryByText("Searching…")).toBeNull();
  expect(screen.getByText(/No matching frozen evidence/)).toBeTruthy();
 });

 it("positions and focuses citation evidence only after its content renders", async () => {
  const pending = deferred<Response>();
  mockFetch(path => path.includes("?citation=") ? pending.promise : undefined);
  await open();
  const scroll = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(function(this: Element) {
    expect(this.textContent).toBe("Exact cited evidence");
    expect(screen.getByText("query:8 · row:3 · revision 7")).toBeTruthy();
  });
  fireEvent.click(screen.getByRole("button", { name: "Open citation [S3]" }));
  expect(screen.getByRole("status").textContent).toBe("Opening cited evidence…");
  expect(scroll).not.toHaveBeenCalled();
  await act(async () => pending.resolve(response(evidence(47, "direct", [source]))));
  expect(scroll).toHaveBeenCalledWith({ block: "start", behavior: "instant" });
  expect(document.activeElement).toBe(screen.getByRole("heading", {name: "Exact cited evidence"}));
 });
