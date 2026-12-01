import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

type Handler = (init?: RequestInit) => { status: number; body?: unknown };

function stubApi(routes: Record<string, Handler>) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const handler = routes[`${init?.method ?? "GET"} ${url}`];
      if (!handler) throw new Error(`unexpected request ${url}`);
      const { status, body } = handler(init);
      return { ok: status < 400, status, json: async () => body };
    }),
  );
  return calls;
}

const health = () => ({ status: 200, body: { status: "ok", database: "ok", redis: "ok" } });

test("an unauthenticated visitor is sent to the login page", async () => {
  stubApi({ "GET /api/v1/auth/session": () => ({ status: 401 }) });
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeTruthy();
});

test("logging in with remember me sends the flag and shows the app", async () => {
  let loggedIn = false;
  const calls = stubApi({
    "GET /api/v1/auth/session": () =>
      loggedIn ? { status: 200, body: { id: 1, email: "a@b.co" } } : { status: 401 },
    "POST /api/v1/auth/login": () => {
      loggedIn = true;
      return { status: 200, body: { id: 1, email: "a@b.co" } };
    },
    "GET /api/v1/health": health,
  });
  render(<App />);
  await screen.findByRole("heading", { name: "Log in" });

  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@b.co" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "hunter2hunter2" } });
  fireEvent.click(screen.getByLabelText("Remember me"));
  fireEvent.click(screen.getByRole("button", { name: "Log in" }));

  expect(await screen.findByRole("button", { name: "Log out" })).toBeTruthy();
  expect(screen.queryByText(/API:/)).toBeNull();
  const login = calls.find((c) => c.url === "/api/v1/auth/login")!;
  expect(JSON.parse(login.init!.body as string)).toEqual({
    email: "a@b.co",
    password: "hunter2hunter2",
    remember_me: true,
  });
});

test("a wrong password shows an error and stays on the login page", async () => {
  stubApi({
    "GET /api/v1/auth/session": () => ({ status: 401 }),
    "POST /api/v1/auth/login": () => ({ status: 401, body: { detail: "Invalid email or password" } }),
  });
  render(<App />);
  await screen.findByRole("heading", { name: "Log in" });
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@b.co" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrongwrong" } });
  fireEvent.click(screen.getByRole("button", { name: "Log in" }));
  expect(await screen.findByText("Invalid email or password", { exact: false })).toBeTruthy();
});

test("an unreachable API shows an error toast and no health text", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url === "/api/v1/auth/session") return { ok: true, status: 200, json: async () => ({ id: 1, email: "a@b.co" }) };
      if (url === "/api/v1/profile") return { ok: true, status: 200, json: async () => ({}) };
      throw new Error("network down");
    }),
  );
  render(<App />);
  expect(await screen.findByText("Could not reach the API", { exact: false })).toBeTruthy();
  expect(screen.queryByText(/API: /)).toBeNull();
});

test("a visitor can switch to sign up and join", async () => {
  const calls = stubApi({
    "GET /api/v1/auth/session": () => ({ status: 401 }),
    "POST /api/v1/auth/signup": () => ({ status: 201, body: { id: 2, email: "n@b.co" } }),
    "GET /api/v1/health": health,
  });
  render(<App />);
  await screen.findByRole("heading", { name: "Log in" });
  fireEvent.click(screen.getByRole("button", { name: "Sign up instead" }));
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "n@b.co" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "hunter2hunter2" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign up" }));
  expect(await screen.findByRole("button", { name: "Log out" })).toBeTruthy();
  expect(calls.some((c) => c.url === "/api/v1/auth/signup")).toBe(true);
});

test("logging out returns to the login page", async () => {
  const calls = stubApi({
    "GET /api/v1/auth/session": () => ({ status: 200, body: { id: 1, email: "a@b.co" } }),
    "GET /api/v1/health": health,
    "POST /api/v1/auth/logout": () => ({ status: 204 }),
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Log out" }));
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeTruthy();
  await waitFor(() => expect(calls.some((c) => c.url === "/api/v1/auth/logout")).toBe(true));
});

test("the home page includes the ICP section", async () => {
  stubApi({
    "GET /api/v1/auth/session": () => ({ status: 200, body: { id: 1, email: "a@b.co" } }),
    "GET /api/v1/health": health,
    "GET /api/v1/profile": () => ({ status: 200, body: {} }),
    "GET /api/v1/icps": () => ({ status: 200, body: [] }),
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "ICPs" }));
  expect(await screen.findByRole("heading", { name: "Ideal customer profiles" })).toBeTruthy();
});

test("the app lands on the Dashboard, and the sidebar switches between Dashboard, Profile and ICPs", async () => {
  stubApi({
    "GET /api/v1/auth/session": () => ({ status: 200, body: { id: 1, email: "a@b.co" } }),
    "GET /api/v1/health": health,
    "GET /api/v1/accounts": () => ({ status: 200, body: [] }),
    "GET /api/v1/drafts": () => ({ status: 200, body: [] }),
    "GET /api/v1/profile": () => ({ status: 200, body: {} }),
    "GET /api/v1/icps": () => ({ status: 200, body: [] }),
  });
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Dashboard" }).getAttribute("aria-current")).toBe("page");
  fireEvent.click(screen.getByRole("button", { name: "Profile" }));
  expect(await screen.findByRole("heading", { name: "Seller profile" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "ICPs" }));
  expect(await screen.findByRole("heading", { name: "Ideal customer profiles" })).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Seller profile" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Profile" }));
  expect(await screen.findByRole("heading", { name: "Seller profile" })).toBeTruthy();
});

test("a researched Company and the typed domain survive switching tabs", async () => {
  stubApi({
    "GET /api/v1/auth/session": () => ({ status: 200, body: { id: 1, email: "a@b.co" } }),
    "GET /api/v1/health": health,
    "GET /api/v1/accounts": () => ({ status: 200, body: [] }),
    "GET /api/v1/drafts": () => ({ status: 200, body: [] }),
    "GET /api/v1/icps": () => ({ status: 200, body: [] }),
    "POST /api/v1/companies": () => ({
      status: 200,
      body: {
        id: 5, domain: "acme.example", name: "Acme Robotics", low_data: false, facts: [], signals: [],
        open_roles: [], tech_stack: [], unverified_count: 0, suggested_contacts: [], latest_match: null,
      },
    }),
    "GET /api/v1/accounts/5": () => ({
      status: 200,
      body: { company_id: 5, status: "new", notes: "", dismissal_reason: null, dismissal_note: null, activity: [] },
    }),
    "GET /api/v1/companies/5/drafts": () => ({ status: 200, body: [] }),
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Companies" }));
  fireEvent.change(screen.getByLabelText("Company domain"), { target: { value: "acme.example" } });
  fireEvent.click(screen.getByRole("button", { name: "Research" }));
  await screen.findByText("Acme Robotics");

  fireEvent.click(screen.getByRole("button", { name: "ICPs" }));
  expect(await screen.findByRole("heading", { name: "Ideal customer profiles" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Companies" }));

  expect(screen.getByText("Acme Robotics")).toBeTruthy();
  expect((screen.getByLabelText("Company domain") as HTMLInputElement).value).toBe("acme.example");
});

test("a session that expires mid-use sends the user back to login", async () => {
  stubApi({
    "GET /api/v1/auth/session": () => ({ status: 200, body: { id: 1, email: "a@b.co" } }),
    "GET /api/v1/health": () => ({ status: 401 }),
  });
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeTruthy();
});
