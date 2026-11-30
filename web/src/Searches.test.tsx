import { act, cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Searches } from "./Searches";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

class FakeEventSource {
  static last: FakeEventSource | null = null;
  listeners: Record<string, ((e: MessageEvent) => void)[]> = {};
  closed = false;
  constructor(public url: string) {
    FakeEventSource.last = this;
  }
  addEventListener(name: string, fn: (e: MessageEvent) => void) {
    (this.listeners[name] ??= []).push(fn);
  }
  close() {
    this.closed = true;
  }
  emit(name: string, data: unknown) {
    act(() => this.listeners[name]?.forEach((fn) => fn({ data: JSON.stringify(data) } as MessageEvent)));
  }
}

const match = (over: Record<string, unknown> = {}) => ({
  id: 1,
  company_id: 5,
  domain: "acme.example",
  name: null,
  low_data: false,
  status: "pending",
  error: null,
  fit_score: null,
  timing_score: null,
  score: null,
  explanation: null,
  ...over,
});

function stubApi(searchStatus = "running", served: unknown[] | null = null) {
  const requests: { method: string; url: string; body?: any }[] = [];
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      requests.push({ method, url, body: init?.body ? JSON.parse(init.body as string) : undefined });
      if (url === "/api/v1/icps") return { ok: true, status: 200, json: async () => [{ id: 3, name: "DACH fintech" }] };
      if (url === "/api/v1/searches" && method === "POST")
        return {
          ok: true,
          status: 201,
          json: async () => ({ id: 9, query: "fintechs", status: searchStatus, error: null, matches: [match()] }),
        };
      if (url.startsWith("/api/v1/searches/9?"))
        return served
          ? { ok: true, status: 200, json: async () => ({ id: 9, matches: served }) }
          : { ok: false, status: 404, json: async () => null };
      throw new Error(`unexpected request ${method} ${url}`);
    }),
  );
  return requests;
}

test("a search starts from a plain-English query and matches fill in live", async () => {
  const requests = stubApi();
  renderWithToaster(<Searches />);

  fireEvent.change(screen.getByLabelText("Who are you looking for?"), { target: { value: "fintechs" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));

  expect(await screen.findByText("acme.example")).toBeTruthy();
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ count: 20, query: "fintechs" });
  const stream = FakeEventSource.last!;
  expect(stream.url).toBe("/api/v1/searches/9/events");

  stream.emit("match", match({ status: "done", name: "Acme" }));
  expect(await screen.findByText("Acme")).toBeTruthy();
  expect(screen.getByText("Researched")).toBeTruthy();

  stream.emit("match", match({ id: 2, domain: "beta.example", status: "failed", error: "Research failed for this Company." }));
  stream.emit("done", { status: "completed", error: null });
  expect(await screen.findByText("Done: 1 researched, 1 failed.", { exact: false })).toBeTruthy();
  expect(screen.getByText("Research failed for this Company.")).toBeTruthy();
  expect(stream.closed).toBe(true);
});

test("a search can start from a saved ICP", async () => {
  const requests = stubApi();
  renderWithToaster(<Searches />);

  fireEvent.change(await screen.findByLabelText("Or use an ICP"), { target: { value: "3" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));

  await screen.findByText("acme.example");
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ count: 20, icp_id: 3 });
});

test("matches show their scores and explanation", async () => {
  stubApi();
  renderWithToaster(<Searches />);
  fireEvent.change(screen.getByLabelText("Who are you looking for?"), { target: { value: "fintechs" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await screen.findByText("acme.example");

  FakeEventSource.last!.emit(
    "match",
    match({ status: "done", score: 88, fit_score: 80, timing_score: 100, explanation: "Located in Germany." }),
  );

  expect(await screen.findByText("Score 88")).toBeTruthy();
  expect(screen.getByText(/Fit 80/)).toBeTruthy();
  expect(screen.getByText("Located in Germany.")).toBeTruthy();
});

test("sort and filter controls ask the server and show the matches it returns", async () => {
  const requests = stubApi("running", [
    match({ id: 2, domain: "beta.example", status: "done", score: 90, fit_score: 80, timing_score: 100 }),
  ]);
  renderWithToaster(<Searches />);
  fireEvent.change(screen.getByLabelText("Who are you looking for?"), { target: { value: "fintechs" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await screen.findByText("acme.example");

  fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: "timing" } });
  fireEvent.change(screen.getByLabelText("Signal type"), { target: { value: "hiring" } });
  fireEvent.change(screen.getByLabelText("Location"), { target: { value: "Germany" } });

  expect(await screen.findByText("beta.example")).toBeTruthy();
  expect(screen.queryByText("acme.example")).toBeNull();
  const last = requests.filter((r) => r.url.startsWith("/api/v1/searches/9?")).pop()!;
  expect(last.url).toBe("/api/v1/searches/9?sort=timing&signal_type=hiring&location=Germany");
});

test("the results page shows the filters Scout parsed from a plain-English query", async () => {
  stubApi("completed", [match({ status: "done", name: "Acme" })]);
  const fetchMock = vi.mocked(fetch);
  const base = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (url: any, init?: any) => {
    if (String(url).startsWith("/api/v1/searches/9?")) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          id: 9,
          matches: [match({ status: "done", name: "Acme" })],
          filters: { location: ["Bangalore"], industry: [], size: "5-50", stage: [], tech: [], signals: ["hiring"] },
        }),
      } as Response;
    }
    return base(url, init);
  });
  renderWithToaster(<Searches />);

  fireEvent.change(screen.getByLabelText("Who are you looking for?"), { target: { value: "fintechs" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));

  expect(await screen.findByText("Scout understood: Location: Bangalore · Size: 5-50 · Wants: hiring")).toBeTruthy();
});

test("a match that scores 0 is dropped from the list and counted as hidden in the done toast", async () => {
  stubApi();
  renderWithToaster(<Searches />);

  fireEvent.change(screen.getByLabelText("Who are you looking for?"), { target: { value: "fintechs" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText("acme.example")).toBeTruthy();
  const stream = FakeEventSource.last!;

  stream.emit("match", match({ status: "done", name: "Acme", fit_score: 0, timing_score: 0, score: 0 }));
  stream.emit("match", match({ id: 2, domain: "beta.example", status: "done", name: "Beta", fit_score: 50, timing_score: 60, score: 54 }));
  stream.emit("done", { status: "completed", error: null });

  expect(await screen.findByText("Beta")).toBeTruthy();
  expect(screen.queryByText("Acme")).toBeNull();
  expect(screen.queryByText("acme.example")).toBeNull();
  expect(await screen.findByText("Done: 2 researched, 1 hidden with no fit or signals.", { exact: false })).toBeTruthy();
});

test("a match's name opens that company", async () => {
  stubApi();
  const opened: number[] = [];
  renderWithToaster(<Searches onOpenCompany={(id) => opened.push(id)} />);
  fireEvent.change(screen.getByLabelText("Who are you looking for?"), { target: { value: "fintechs" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await screen.findByText("acme.example");

  FakeEventSource.last!.emit("match", match({ status: "done", name: "Acme", company_id: 42 }));
  fireEvent.click(await screen.findByRole("button", { name: "Acme" }));
  expect(opened).toEqual([42]);
});
