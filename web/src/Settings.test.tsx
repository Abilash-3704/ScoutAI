import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { AccountPanel } from "./AccountPanel";
import { Settings } from "./Settings";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

type Req = { method: string; url: string; body?: any };

function stub(handler: (req: Req) => unknown) {
  const requests: Req[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const req = {
        method: init?.method ?? "GET",
        url,
        body: init?.body ? JSON.parse(init.body as string) : undefined,
      };
      if (url === "/api/v1/tokens") return { ok: true, status: 200, json: async () => [] }; // ApiTokens has its own tests
      if (url === "/api/v1/integrations/hubspot") return { ok: true, status: 200, json: async () => ({ connected: false }) }; // Integrations has its own tests
      requests.push(req);
      const out = handler(req) as { status?: number; body?: unknown };
      const status = out.status ?? 200;
      return { ok: status < 400, status, json: async () => out.body };
    }),
  );
  return requests;
}

test("settings lists exclusions by kind, adds one and removes one", async () => {
  let next = 3;
  const requests = stub((r) => {
    if (r.method === "GET") return { body: [{ id: 1, kind: "domain", value: "rival.com" }] };
    if (r.method === "POST") return { status: 201, body: { id: next++, ...r.body } };
    return { status: 204 };
  });
  renderWithToaster(<Settings />);

  expect(await screen.findByText("rival.com")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Add to industries"), { target: { value: "gambling" } });
  fireEvent.click(screen.getAllByRole("button", { name: "Add" })[2]);
  expect(await screen.findByText("gambling")).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({
    method: "POST",
    url: "/api/v1/exclusions",
    body: { kind: "industry", value: "gambling" },
  });

  fireEvent.click(screen.getByRole("button", { name: "Remove rival.com" }));
  await waitFor(() => expect(screen.queryByText("rival.com")).toBeNull());
  expect(requests[requests.length - 1]).toMatchObject({ method: "DELETE", url: "/api/v1/exclusions/1" });
});

test("settings shows the server's message when an entry is rejected", async () => {
  stub((r) =>
    r.method === "GET" ? { body: [] } : { status: 422, body: { detail: "Enter a valid domain" } },
  );
  renderWithToaster(<Settings />);
  fireEvent.change(await screen.findByLabelText("Add to domains"), { target: { value: "x y" } });
  fireEvent.click(screen.getAllByRole("button", { name: "Add" })[1]);

  expect(await screen.findByText("Enter a valid domain", { exact: false })).toBeTruthy();
});

const account = (over: Record<string, unknown> = {}) => ({
  company_id: 7,
  status: "new",
  notes: "",
  dismissal_reason: null,
  dismissal_note: null,
  activity: [],
  ...over,
});

test("the account panel changes status and shows the activity history", async () => {
  const requests = stub((r) =>
    r.method === "GET"
      ? { body: account() }
      : {
          body: account({
            status: "reviewing",
            activity: [
              { id: 1, kind: "status_change", from_status: "new", to_status: "reviewing", detail: null, created_at: "" },
            ],
          }),
        },
  );
  renderWithToaster(<AccountPanel companyId={7} />);

  fireEvent.click(await screen.findByRole("button", { name: "Reviewing" }));

  expect(await screen.findByText("Moved from new to reviewing")).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({ method: "PATCH", url: "/api/v1/accounts/7", body: { status: "reviewing" } });
});

test("dismissing sends a reason from the fixed list and an optional note", async () => {
  const requests = stub((r) =>
    r.method === "GET"
      ? { body: account() }
      : { body: account({ status: "dismissed", dismissal_reason: "competitor" }) },
  );
  renderWithToaster(<AccountPanel companyId={7} />);

  fireEvent.click(await screen.findByRole("button", { name: "Not a fit" }));
  fireEvent.change(screen.getByLabelText("Why is it not a fit?"), { target: { value: "competitor" } });
  fireEvent.change(screen.getByLabelText("Note (optional)"), { target: { value: "sells payroll" } });
  fireEvent.click(screen.getByRole("button", { name: "Dismiss company" }));

  await waitFor(() =>
    expect(requests[requests.length - 1]).toMatchObject({
      method: "POST",
      url: "/api/v1/accounts/7/dismiss",
      body: { reason: "competitor", note: "sells payroll" },
    }),
  );
  expect(await screen.findByText("You dismissed this company")).toBeTruthy();
});
