import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Dashboard } from "./Dashboard";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const row = (over: Record<string, unknown> = {}) => ({
  company_id: 5,
  name: "Acme",
  domain: "acme.example",
  low_data: false,
  status: "reviewing",
  notes: "Met Jane at the Lisbon summit",
  latest_match: { score: 82, fit_score: 90, timing_score: 70 },
  signal_count: 2,
  hottest_signal: { type: "funding", summary: "Series A of $10M", occurred_on: "2026-11-01" },
  updated_at: "2026-11-20T10:00:00Z",
  ...over,
});

const rows = [
  row(),
  row({
    company_id: 6,
    name: "Globex",
    domain: "globex.example",
    status: "new",
    notes: "",
    latest_match: null,
    signal_count: 0,
    hottest_signal: null,
    low_data: true,
  }),
];

function stubApi(accounts: unknown[], pendingDrafts = 3) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url === "/api/v1/accounts") return { ok: true, status: 200, json: async () => accounts };
      if (url === "/api/v1/drafts") return { ok: true, status: 200, json: async () => Array(pendingDrafts).fill({}) };
      throw new Error(`unexpected request ${url}`);
    }),
  );
}

test("it summarises the researched Companies, saved notes, waiting Drafts and Signals", async () => {
  stubApi(rows);
  renderWithToaster(<Dashboard />);

  const summary = await screen.findByLabelText("Summary");
  expect(within(summary).getByText("Companies researched").previousElementSibling?.textContent).toBe("2");
  expect(within(summary).getByText("Notes saved").previousElementSibling?.textContent).toBe("1");
  expect(within(summary).getByText("Signals found").previousElementSibling?.textContent).toBe("2");
  expect(await within(summary).findByText("Drafts waiting")).toBeTruthy();
  expect(within(summary).getByText("Drafts waiting").previousElementSibling?.textContent).toBe("3");
});

test("every researched Company is listed with status, score, Signals and a notes preview", async () => {
  stubApi(rows);
  renderWithToaster(<Dashboard />);

  const acme = (await screen.findByText("Acme")).closest("tr")!;
  expect(within(acme).getByText("acme.example")).toBeTruthy();
  expect(within(acme).getByText("reviewing")).toBeTruthy();
  expect(within(acme).getByText("82")).toBeTruthy();
  expect(within(acme).getByText(/Series A of \$10M/)).toBeTruthy();
  expect(within(acme).getByText(/Met Jane at the Lisbon summit/)).toBeTruthy();
  const globex = screen.getByText("Globex").closest("tr")!;
  expect(within(globex).getByText("low data")).toBeTruthy();
});

test("typing filters by name, domain or notes, and the status filter narrows the list", async () => {
  stubApi(rows);
  renderWithToaster(<Dashboard />);
  await screen.findByText("Acme");

  fireEvent.change(screen.getByLabelText("Search companies"), { target: { value: "lisbon" } });
  expect(screen.queryByText("Globex")).toBeNull();
  expect(screen.getByText("Acme")).toBeTruthy();

  fireEvent.change(screen.getByLabelText("Search companies"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "new" } });
  expect(screen.queryByText("Acme")).toBeNull();
  expect(screen.getByText("Globex")).toBeTruthy();
});

test("clicking a Company opens it", async () => {
  stubApi(rows);
  const open = vi.fn();
  renderWithToaster(<Dashboard onOpenCompany={open} />);

  fireEvent.click(await screen.findByRole("button", { name: "Open Acme" }));

  expect(open).toHaveBeenCalledWith(5);
});

test("with nothing researched yet it says how to start", async () => {
  stubApi([], 0);
  renderWithToaster(<Dashboard />);

  expect(await screen.findByText(/No companies researched yet/)).toBeTruthy();
});
