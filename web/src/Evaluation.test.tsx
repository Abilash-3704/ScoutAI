import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Evaluation } from "./Evaluation";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const run = (over: Record<string, unknown> = {}) => ({
  id: 2,
  created_at: "2026-02-01T10:00:00Z",
  mode: "replay",
  model: "claude-sonnet-5-5",
  prompt_version: "company_extract.v3",
  companies: 24,
  fact_precision: 0.982,
  hallucination_rate: 0.034,
  freshness_accuracy: 0.958,
  claim_check_pass_rate: 0.875,
  details: {},
  ...over,
});

const older = run({
  id: 1,
  created_at: "2026-01-20T10:00:00Z",
  prompt_version: "company_extract.v2",
  fact_precision: 0.9,
  claim_check_pass_rate: null,
});

function stub(body: unknown, ok = true) {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok, status: ok ? 200 : 500, json: async () => body })));
}

const reports = { total: 3, facts_reported: 2, facts_shown: 200, report_rate: 0.01 };

test("shows the latest run's four metrics with the model and prompt version", async () => {
  stub({ latest: run(), history: [run(), older], fact_reports: reports });
  renderWithToaster(<Evaluation />);

  const latest = await screen.findByRole("region", { name: "Latest run" });
  expect(within(latest).getByText("Fact precision").nextSibling?.textContent).toBe("98.2%");
  expect(within(latest).getByText("Hallucination rate").nextSibling?.textContent).toBe("3.4%");
  expect(within(latest).getByText("Signal freshness accuracy").nextSibling?.textContent).toBe("95.8%");
  expect(within(latest).getByText("Claim-check pass rate").nextSibling?.textContent).toBe("87.5%");
  expect(within(latest).getByText(/claude-sonnet-5-5/)).toBeTruthy();
  expect(within(latest).getByText(/company_extract\.v3/)).toBeTruthy();
});

test("lists earlier runs in a history table", async () => {
  stub({ latest: run(), history: [run(), older], fact_reports: reports });
  renderWithToaster(<Evaluation />);

  const table = await screen.findByRole("table", { name: "Run history" });
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows).toHaveLength(2);
  expect(within(rows[1]).getByText("company_extract.v2")).toBeTruthy();
  expect(within(rows[1]).getByText("90.0%")).toBeTruthy();
  expect(within(rows[1]).getByText("n/a")).toBeTruthy(); // a metric that could not be computed
});

test("shows how many wrong-fact reports users have filed", async () => {
  stub({ latest: run(), history: [run()], fact_reports: reports });
  renderWithToaster(<Evaluation />);

  const section = await screen.findByRole("region", { name: "Fact reports" });
  expect(within(section).getByText(/3 reports/)).toBeTruthy();
  expect(within(section).getByText(/2 facts/)).toBeTruthy();
});

test("with no runs yet it says how to create one", async () => {
  stub({ latest: null, history: [], fact_reports: { total: 0, facts_reported: 0, facts_shown: 0, report_rate: null } });
  renderWithToaster(<Evaluation />);

  expect(await screen.findByText(/No eval runs yet/)).toBeTruthy();
  expect(screen.getByText(/scout\.evalcli run/)).toBeTruthy();
});

test("a failed load raises a toast", async () => {
  stub({}, false);
  renderWithToaster(<Evaluation />);

  expect(await screen.findByText("Could not load the evaluation")).toBeTruthy();
});
