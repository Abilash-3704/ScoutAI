import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { DraftPanel } from "./DraftPanel";
import { Drafts } from "./Drafts";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const passed = { status: "passed", rewritten: false, claims: [] };
const step = (id: number, day: number, kind: string, extra = {}) => ({
  id,
  company_id: 5,
  company_name: "Acme",
  kind,
  contact_role: "CFO",
  version: 1,
  tone: null,
  status: "pending",
  account_status: "new",
  copy_only: false,
  sequence_id: 10,
  step_day: day,
  subject: `Subject day ${day}`,
  body: `Body day ${day}.`,
  claim_check: passed,
  facts: [],
  ...extra,
});
const sequence = {
  id: 10,
  company_id: 5,
  contact_role: "CFO",
  drafts: [step(10, 1, "first_email"), step(11, 4, "follow_up_d4"), step(12, 10, "follow_up_d10")],
};
const note = step(20, 0, "linkedin_note", {
  copy_only: true,
  sequence_id: null,
  step_day: null,
  subject: "",
  body: "Hi, I saw Acme builds payroll software.",
});

type Req = { method: string; url: string; body?: any };

function stubApi(routes: Record<string, unknown>, lists: Record<string, unknown> = {}) {
  const requests: Req[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      requests.push({ method, url, body: init?.body ? JSON.parse(init.body as string) : undefined });
      const key = Object.keys(routes).find((k) => `${method} ${url}`.endsWith(k));
      if (key) return { ok: true, status: 200, json: async () => routes[key] };
      if (method === "GET") return { ok: true, status: 200, json: async () => lists[url] ?? [] };
      return { ok: false, status: 404, json: async () => ({}) };
    }),
  );
  return requests;
}

test("generating a Sequence shows each step with its day", async () => {
  const requests = stubApi({ "POST /api/v1/accounts/5/sequences": sequence });
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.change(screen.getByLabelText("Contact role"), { target: { value: "CFO" } });
  fireEvent.click(screen.getByRole("button", { name: "Generate sequence" }));

  expect(await screen.findByText("Subject day 10")).toBeTruthy();
  expect(screen.getByText("Day 1")).toBeTruthy();
  expect(screen.getByText("Day 4")).toBeTruthy();
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ contact_role: "CFO" });
});

test("approving a Sequence posts the version of every step and marks them approved", async () => {
  const approved = { ...sequence, drafts: sequence.drafts.map((d) => ({ ...d, status: "approved", approved_version: 1 })) };
  const requests = stubApi(
    { "POST /api/v1/accounts/5/sequences/10/approve": approved },
    { "/api/v1/accounts/5/sequences": [sequence] },
  );
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.click(await screen.findByRole("button", { name: "Approve sequence" }));

  await waitFor(() => expect(screen.getAllByText(/Approved \(version 1\)/)).toHaveLength(3));
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ versions: { "10": 1, "11": 1, "12": 1 } });
  expect(screen.queryByRole("button", { name: "Approve sequence" })).toBeNull();
});

test("a LinkedIn note is generated, shown without a subject, and can only be copied", async () => {
  const requests = stubApi({
    "POST /api/v1/accounts/5/linkedin-notes": note,
    "POST /api/v1/accounts/5/drafts/20/approve": { ...note, status: "approved", approved_version: 1 },
  });
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.change(screen.getByLabelText("Contact role"), { target: { value: "CFO" } });
  fireEvent.click(screen.getByRole("button", { name: "Generate LinkedIn note" }));

  expect(await screen.findByText("Hi, I saw Acme builds payroll software.")).toBeTruthy();
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ contact_role: "CFO" });
  expect(screen.getByText("Copy only")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Suggest subjects" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect(screen.queryByLabelText("Subject")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  fireEvent.click(screen.getByRole("button", { name: "Approve" }));
  fireEvent.click(await screen.findByRole("button", { name: "Copy to clipboard" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith("Hi, I saw Acme builds payroll software."));
});

test("the queue bulk-approves only the high-confidence pending drafts", async () => {
  const flagged = step(30, 0, "first_email", {
    company_id: 6,
    company_name: "Beta",
    sequence_id: null,
    step_day: null,
    claim_check: { status: "flagged", rewritten: true, claims: [] },
  });
  const solo = step(31, 0, "first_email", { company_id: 7, company_name: "Gamma", sequence_id: null });
  const requests = stubApi(
    {
      "POST /api/v1/drafts/bulk-approve": {
        approved: [{ ...solo, draft_id: 31, status: "approved", approved_version: 1 }],
        skipped: [],
      },
    },
    { "/api/v1/drafts?status=pending": [flagged, solo] },
  );
  renderWithToaster(<Drafts />);

  const button = await screen.findByRole("button", { name: "Approve 1 high-confidence draft" });
  fireEvent.click(button);

  await waitFor(() => expect(requests.some((r) => r.method === "POST")).toBe(true));
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({
    items: [{ company_id: 7, draft_id: 31, version: 1 }],
  });
  const gamma = (await screen.findByText("Gamma")).closest("li")!;
  expect(await within(gamma).findByText(/Approved \(version 1\)/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /high-confidence/ })).toBeNull();
  expect(screen.getByText("Beta")).toBeTruthy(); // flagged one is left for one-by-one review
});
