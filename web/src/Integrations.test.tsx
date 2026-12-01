import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Integrations } from "./Integrations";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

type Req = { method: string; url: string };

function stub(handler: (req: Req) => unknown) {
  const requests: Req[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const req = { method: init?.method ?? "GET", url };
      requests.push(req);
      const out = handler(req) as { status?: number; body?: unknown };
      const status = out.status ?? 200;
      return { ok: status < 400, status, json: async () => out.body };
    }),
  );
  return requests;
}

test("connecting sends the user to HubSpot's authorize page", async () => {
  const go = vi.fn();
  const requests = stub((r) =>
    r.method === "GET"
      ? { body: { connected: false } }
      : { body: { authorize_url: "https://app.hubspot.com/oauth/authorize?state=s" } },
  );
  renderWithToaster(<Integrations navigate={go} />);

  fireEvent.click(await screen.findByRole("button", { name: "Connect HubSpot" }));

  await waitFor(() => expect(go).toHaveBeenCalledWith("https://app.hubspot.com/oauth/authorize?state=s"));
  expect(requests[requests.length - 1]).toMatchObject({ method: "POST", url: "/api/v1/integrations/hubspot" });
});

test("a connected HubSpot shows its account and can be disconnected", async () => {
  const requests = stub((r) =>
    r.method === "GET"
      ? { body: { connected: true, account: "acme.example", connected_at: "2026-01-02T00:00:00Z" } }
      : { status: 204 },
  );
  renderWithToaster(<Integrations navigate={vi.fn()} />);

  expect(await screen.findByText("Connected to acme.example", { exact: false })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Disconnect HubSpot" }));

  expect(await screen.findByRole("button", { name: "Connect HubSpot" })).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({ method: "DELETE", url: "/api/v1/integrations/hubspot" });
  expect(await screen.findByText("Disconnected HubSpot")).toBeTruthy();
});

test("the server's setup message is shown when HubSpot is not configured", async () => {
  stub((r) =>
    r.method === "GET"
      ? { body: { connected: false } }
      : { status: 503, body: { detail: "Set SCOUT_HUBSPOT_CLIENT_ID" } },
  );
  renderWithToaster(<Integrations navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("button", { name: "Connect HubSpot" }));

  expect(await screen.findByText("Set SCOUT_HUBSPOT_CLIENT_ID", { exact: false })).toBeTruthy();
});

test("coming back from HubSpot says whether it worked", async () => {
  window.history.replaceState(null, "", "/?hubspot=failed");
  stub(() => ({ body: { connected: false } }));
  renderWithToaster(<Integrations navigate={vi.fn()} />);

  expect(await screen.findByText("HubSpot was not connected", { exact: false })).toBeTruthy();
  expect(window.location.search).toBe("");
});

test("failed syncs are listed with the reason and can be retried", async () => {
  let failed = [{ id: 7, company: "Acme", domain: "acme.example", error: "HubSpot is unavailable right now." }];
  const requests = stub((r) => {
    if (r.url === "/api/v1/integrations/hubspot")
      return { body: { connected: true, account: "acme.example", connected_at: "2026-01-02T00:00:00Z" } };
    if (r.method === "POST") {
      failed = [];
      return { body: { id: 7, status: "synced" } };
    }
    return { body: failed };
  });
  renderWithToaster(<Integrations navigate={vi.fn()} />);

  expect(await screen.findByText("HubSpot is unavailable right now.", { exact: false })).toBeTruthy();
  expect(screen.getByText(/^Acme/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));

  await waitFor(() => expect(screen.queryByText("HubSpot is unavailable right now.", { exact: false })).toBeNull());
  expect(requests).toContainEqual({ method: "POST", url: "/api/v1/integrations/hubspot/syncs/7/retry" });
  expect(await screen.findByText("Sent to HubSpot")).toBeTruthy();
});
