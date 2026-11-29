import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { DraftPanel } from "./DraftPanel";
import { renderWithToasts } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const draft = {
  id: 1,
  company_id: 5,
  kind: "first_email",
  contact_role: "CFO",
  version: 1,
  subject: "Payroll",
  body: "Acme builds payroll software and has 900 employees.",
  fact_ids: [7],
  claim_check: {
    status: "flagged",
    rewritten: true,
    claims: [
      { text: "builds payroll software", source: "fact", fact_id: 7, mapped: true },
      { text: "has 900 employees", source: "none", fact_id: null, mapped: false },
    ],
  },
  facts: [
    {
      id: 7,
      kind: "description",
      value: "payroll software",
      source_url: "https://acme.example/",
      evidence: "Acme builds payroll software",
    },
  ],
};

function stubApi(existing: unknown[] = []) {
  const requests: { method: string; url: string; body?: any }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      requests.push({ method, url, body: init?.body ? JSON.parse(init.body as string) : undefined });
      if (method === "POST") return { ok: true, status: 201, json: async () => draft };
      return { ok: true, status: 200, json: async () => existing };
    }),
  );
  return requests;
}

test("generating a draft posts the contact role and highlights each claim with its Fact and source", async () => {
  const requests = stubApi();
  renderWithToasts(<DraftPanel companyId={5} />);

  fireEvent.change(screen.getByLabelText("Contact role"), { target: { value: "CFO" } });
  fireEvent.click(screen.getByRole("button", { name: "Generate first email" }));

  const claim = await screen.findByText("builds payroll software");
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ contact_role: "CFO" });
  expect(claim.tagName).toBe("MARK");
  expect(claim.getAttribute("title")).toContain("payroll software");
  expect(claim.getAttribute("title")).toContain("https://acme.example/");
  expect(screen.getByText("Payroll")).toBeTruthy();
});

test("claims that stayed unmapped after the rewrite are visibly flagged", async () => {
  stubApi([draft]);
  renderWithToasts(<DraftPanel companyId={5} />);

  const flagged = await screen.findByText("has 900 employees");
  expect(flagged.getAttribute("data-flagged")).toBe("true");
  expect(flagged.getAttribute("title")).toContain("No verified Fact");
  await waitFor(() => expect(screen.getByText(/1 claim could not be matched/)).toBeTruthy());
});
