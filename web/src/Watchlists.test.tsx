import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { Watchlists } from "./Watchlists";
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

const ACME = { company_id: 7, domain: "acme.com", name: "Acme" };

test("lists watchlists with their companies and creates a new one", async () => {
  const requests = stub((r) => {
    if (r.method === "GET") return { body: [{ id: 1, name: "Priority", items: [ACME] }] };
    return { status: 201, body: { id: 2, name: r.body.name, items: [] } };
  });
  renderWithToaster(<Watchlists />);

  expect(await screen.findByText("Priority")).toBeTruthy();
  expect(screen.getByText("Acme")).toBeTruthy();

  fireEvent.change(screen.getByLabelText("New watchlist name"), { target: { value: "Later" } });
  fireEvent.click(screen.getByRole("button", { name: "Create watchlist" }));

  expect(await screen.findByText("Later")).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({ method: "POST", url: "/api/v1/watchlists", body: { name: "Later" } });
  expect(await screen.findByText("Created Later")).toBeTruthy(); // the toast
});

test("adds a company by domain, then removes it", async () => {
  let items: unknown[] = [];
  const requests = stub((r) => {
    if (r.method === "GET") return { body: [{ id: 1, name: "Priority", items }] };
    if (r.method === "POST") {
      items = [ACME];
      return { status: 201, body: { watchlist_id: 1, company_id: 7 } };
    }
    return { status: 204 };
  });
  renderWithToaster(<Watchlists />);
  await screen.findByText("Priority");

  fireEvent.change(screen.getByLabelText("Add a company to Priority"), { target: { value: "acme.com" } });
  fireEvent.click(screen.getByRole("button", { name: "Add company" }));
  expect(await screen.findByText("Acme")).toBeTruthy();
  expect(requests.find((r) => r.method === "POST")).toMatchObject({
    url: "/api/v1/watchlists/1/items",
    body: { domain: "acme.com" },
  });

  fireEvent.click(screen.getByRole("button", { name: "Remove acme.com" }));
  await waitFor(() => expect(screen.queryByText("Acme")).toBeNull());
  expect(requests[requests.length - 1]).toMatchObject({ method: "DELETE", url: "/api/v1/watchlists/1/items/7" });
});

test("renames and deletes a watchlist", async () => {
  const requests = stub((r) => {
    if (r.method === "GET") return { body: [{ id: 1, name: "Priority", items: [] }] };
    if (r.method === "PATCH") return { body: { id: 1, name: r.body.name, items: [] } };
    return { status: 204 };
  });
  renderWithToaster(<Watchlists />);
  await screen.findByText("Priority");

  fireEvent.click(screen.getByRole("button", { name: "Rename Priority" }));
  fireEvent.change(screen.getByLabelText("Rename Priority"), { target: { value: "Hot" } });
  fireEvent.click(screen.getByRole("button", { name: "Save name" }));
  expect(await screen.findByText("Hot")).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({ method: "PATCH", url: "/api/v1/watchlists/1", body: { name: "Hot" } });

  fireEvent.click(screen.getByRole("button", { name: "Delete Hot" }));
  await waitFor(() => expect(screen.queryByText("Hot")).toBeNull());
  expect(requests[requests.length - 1]).toMatchObject({ method: "DELETE", url: "/api/v1/watchlists/1" });
});

test("shows the server's message when a company cannot be added", async () => {
  stub((r) =>
    r.method === "GET"
      ? { body: [{ id: 1, name: "Priority", items: [] }] }
      : { status: 404, body: { detail: "Company not found. Research it first, then add it to a watchlist" } },
  );
  renderWithToaster(<Watchlists />);
  await screen.findByText("Priority");

  fireEvent.change(screen.getByLabelText("Add a company to Priority"), { target: { value: "nope.example" } });
  fireEvent.click(screen.getByRole("button", { name: "Add company" }));

  expect(await screen.findByText(/Research it first/)).toBeTruthy();
});

test("refresh now asks the server to run the weekly job and says so", async () => {
  const requests = stub((r) => (r.method === "GET" ? { body: [] } : { status: 202, body: { queued: true } }));
  renderWithToaster(<Watchlists />);

  fireEvent.click(await screen.findByRole("button", { name: "Refresh now" }));

  expect(await screen.findByText(/Refreshing your watchlists/)).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({ method: "POST", url: "/api/v1/watchlists/refresh" });
});
