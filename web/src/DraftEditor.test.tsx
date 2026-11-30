import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { DraftPanel } from "./DraftPanel";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const base = {
  id: 1,
  company_id: 5,
  kind: "first_email",
  contact_role: "CFO",
  slot: "first_email:CFO",
  version: 1,
  tone: null,
  subject: "Payroll",
  body: "Acme builds payroll software.",
  fact_ids: [7],
  claim_check: {
    status: "passed",
    rewritten: false,
    claims: [{ text: "builds payroll software", source: "fact", fact_id: 7, mapped: true }],
  },
  facts: [
    { id: 7, kind: "description", value: "payroll software", source_url: "https://acme.example/", evidence: "e" },
  ],
};

type Req = { method: string; url: string; body?: any };

/** Routes the Draft endpoints; `routes` maps "METHOD suffix" to a JSON answer. */
function stubApi(routes: Record<string, unknown>, existing: unknown[] = [base]) {
  const requests: Req[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      requests.push({ method, url, body: init?.body ? JSON.parse(init.body as string) : undefined });
      const key = Object.keys(routes).find((k) => `${method} ${url}`.endsWith(k));
      if (key) return { ok: true, status: 200, json: async () => routes[key] };
      if (method === "GET") return { ok: true, status: 200, json: async () => existing };
      return { ok: false, status: 404, json: async () => ({}) };
    }),
  );
  return requests;
}

test("a Draft can be edited inline and saving shows the new version", async () => {
  const edited = { ...base, version: 2, subject: "Hi CFO", body: "Acme builds payroll software for you." };
  const requests = stubApi({ "PUT /api/v1/accounts/5/drafts/1": edited });
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "Hi CFO" } });
  fireEvent.change(screen.getByLabelText("Body"), { target: { value: "Acme builds payroll software for you." } });
  fireEvent.click(screen.getByRole("button", { name: "Save new version" }));

  await waitFor(() => expect(screen.getByText("Version 2")).toBeTruthy());
  const put = requests.find((r) => r.method === "PUT");
  expect(put?.body).toEqual({ subject: "Hi CFO", body: "Acme builds payroll software for you." });
  expect(screen.getByText("Hi CFO")).toBeTruthy();
  expect(screen.queryByLabelText("Body")).toBeNull(); // back to the highlighted view
});

test("switching tone regenerates the Draft in that tone", async () => {
  const toned = { ...base, version: 2, tone: "formal", subject: "Formal hello" };
  const requests = stubApi({ "POST /api/v1/accounts/5/drafts/1/regenerate": toned });
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.click(await screen.findByRole("button", { name: "Formal" }));

  await waitFor(() => expect(screen.getByText("Formal hello")).toBeTruthy());
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ tone: "formal" });
});

test("older versions can be viewed from the history", async () => {
  const v2 = { ...base, version: 2, subject: "Second", body: "Second body." };
  stubApi({ "GET /api/v1/accounts/5/drafts/1/versions": [v2, base] }, [v2]);
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.click(await screen.findByRole("button", { name: "Version history" }));

  const history = await screen.findByRole("list", { name: "Versions" });
  const items = within(history).getAllByRole("listitem");
  expect(items).toHaveLength(2);
  expect(items[1].textContent).toContain("Version 1");
  expect(items[1].textContent).toContain("Acme builds payroll software.");
});

test("generating Variants shows sibling Drafts for the slot", async () => {
  const v2 = { ...base, id: 2, subject: "Variant two" };
  const v3 = { ...base, id: 3, subject: "Variant three" };
  const requests = stubApi({ "POST /api/v1/accounts/5/drafts/1/variants": [v2, v3] });
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.click(await screen.findByRole("button", { name: "Generate variants" }));

  await waitFor(() => expect(screen.getByText("Variant three")).toBeTruthy());
  expect(screen.getByText("Variant two")).toBeTruthy();
  expect(screen.getByText("Payroll")).toBeTruthy();
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ count: 2 });
});

test("subject suggestions can be picked into the edit form", async () => {
  stubApi({ "POST /api/v1/accounts/5/drafts/1/subjects": { subjects: ["Payroll, simplified", "Quick idea"] } });
  renderWithToaster(<DraftPanel companyId={5} />);

  fireEvent.click(await screen.findByRole("button", { name: "Suggest subjects" }));
  fireEvent.click(await screen.findByRole("button", { name: "Quick idea" }));

  expect((screen.getByLabelText("Subject") as HTMLInputElement).value).toBe("Quick idea");
});
