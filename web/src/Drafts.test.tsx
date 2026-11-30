import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Drafts } from "./Drafts";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const draft = {
  id: 3,
  company_id: 5,
  company_name: "Acme",
  contact_role: "CFO",
  version: 2,
  tone: null,
  status: "pending",
  account_status: "new",
  subject: "Payroll",
  body: "Acme builds payroll software.",
  claim_check: { status: "passed", rewritten: false, claims: [] },
  facts: [],
};

function stubApi() {
  const requests: { method: string; url: string; body?: any }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body = init?.body ? JSON.parse(init.body as string) : undefined;
      requests.push({ method, url, body });
      let json: unknown = [draft];
      if (url.endsWith("/approve")) json = { ...draft, status: "approved", approved_version: 2 };
      if (url.endsWith("/reject")) json = { ...draft, status: "rejected", reject_reason: body.reason };
      if (url.endsWith("/contacted")) json = { status: "contacted" };
      return { ok: true, status: 200, json: async () => json };
    }),
  );
  return requests;
}

test("the queue lists pending drafts and approving posts the version shown", async () => {
  const requests = stubApi();
  renderWithToaster(<Drafts />);

  expect(await screen.findByText("Acme")).toBeTruthy();
  expect(requests[0].url).toBe("/api/v1/drafts?status=pending");
  fireEvent.click(screen.getByRole("button", { name: "Approve" }));

  expect(await screen.findByText(/Approved \(version 2\)/)).toBeTruthy();
  const post = requests.find((r) => r.method === "POST")!;
  expect(post.url).toBe("/api/v1/accounts/5/drafts/3/approve");
  expect(post.body).toEqual({ version: 2 });
});

test("rejecting needs a reason", async () => {
  const requests = stubApi();
  renderWithToaster(<Drafts />);
  await screen.findByText("Acme");

  fireEvent.click(screen.getByRole("button", { name: "Reject" }));
  const confirm = screen.getByRole("button", { name: "Confirm reject" }) as HTMLButtonElement;
  expect(confirm.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Reason for rejecting"), { target: { value: "Too salesy" } });
  fireEvent.click(confirm);

  expect(await screen.findByText("Rejected: Too salesy")).toBeTruthy();
  expect(requests.find((r) => r.method === "POST")?.body).toEqual({ version: 2, reason: "Too salesy" });
});

test("an approved draft can be copied and the company marked contacted only by pressing the button", async () => {
  const requests = stubApi();
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  renderWithToaster(<Drafts />);
  await screen.findByText("Acme");
  fireEvent.click(screen.getByRole("button", { name: "Approve" }));
  await screen.findByText(/Approved \(version 2\)/);
  expect(requests.some((r) => r.url.endsWith("/contacted"))).toBe(false);

  fireEvent.click(screen.getByRole("button", { name: "Copy to clipboard" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith("Subject: Payroll\n\nAcme builds payroll software."));
  fireEvent.click(screen.getByRole("button", { name: "Mark contacted" }));

  expect(await screen.findByText("Contacted")).toBeTruthy();
  expect(requests.find((r) => r.url.endsWith("/contacted"))?.method).toBe("POST");
});
