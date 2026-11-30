import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { ApiTokens } from "./ApiTokens";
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
      requests.push(req);
      const out = handler(req) as { status?: number; body?: unknown };
      const status = out.status ?? 200;
      return { ok: status < 400, status, json: async () => out.body };
    }),
  );
  return requests;
}

const token = { id: 1, name: "Claude Desktop", prefix: "scout_ab12", created_at: "2026-01-02T00:00:00Z", last_used_at: null };

test("a new token's secret is shown once, then only its prefix is listed", async () => {
  const requests = stub((r) =>
    r.method === "GET"
      ? { body: [] }
      : { status: 201, body: { ...token, token: "scout_ab12SECRETVALUE" } },
  );
  renderWithToaster(<ApiTokens />);

  fireEvent.change(await screen.findByLabelText("Token name"), { target: { value: "Claude Desktop" } });
  fireEvent.click(screen.getByRole("button", { name: "Create token" }));

  expect(await screen.findByText("scout_ab12SECRETVALUE")).toBeTruthy();
  expect(await screen.findByText("Created the token Claude Desktop")).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({
    method: "POST",
    url: "/api/v1/tokens",
    body: { name: "Claude Desktop" },
  });
  expect(screen.getByText("scout_ab12…")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Done, I have copied it" }));
  expect(screen.queryByText("scout_ab12SECRETVALUE")).toBeNull();
});

test("tokens are listed with their last use and can be revoked", async () => {
  const requests = stub((r) =>
    r.method === "GET"
      ? { body: [{ ...token, last_used_at: "2026-02-03T00:00:00Z" }] }
      : { status: 204 },
  );
  renderWithToaster(<ApiTokens />);

  expect(await screen.findByText("Claude Desktop")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Revoke Claude Desktop" }));

  await waitFor(() => expect(screen.queryByText("Claude Desktop")).toBeNull());
  expect(requests[requests.length - 1]).toMatchObject({ method: "DELETE", url: "/api/v1/tokens/1" });
  expect(await screen.findByText("Revoked the token Claude Desktop")).toBeTruthy();
});

test("the page tells the user where to point their agent", async () => {
  stub(() => ({ body: [] }));
  renderWithToaster(<ApiTokens />);

  expect(await screen.findByText(`${window.location.origin}/api/v1/mcp`)).toBeTruthy();
});
