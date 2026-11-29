import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Companies } from "./Companies";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const fact = (over: Record<string, unknown> = {}) => ({
  id: 1,
  kind: "founding_year",
  value: "2015",
  source_url: "https://acme.example/about",
  evidence: "Founded in 2015 in Berlin",
  state: "verified",
  confidence: 1,
  ...over,
});

const company = (over: Record<string, unknown> = {}) => ({
  id: 7,
  domain: "acme.example",
  name: "Acme",
  low_data: false,
  last_researched_at: "2026-01-01T00:00:00Z",
  facts: [fact()],
  unverified_count: 1,
  pages: [],
  suggested_contacts: [],
  ...over,
});

const unverifiedFact = fact({
  id: 2,
  kind: "description",
  value: "Invoicing for teams",
  state: "unverified",
  evidence: "Acme builds invoicing software",
});

function stubApi(researched: Record<string, unknown>, extra: Record<string, unknown>[] = []) {
  const requests: { method: string; url: string; body?: any }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body = init?.body ? JSON.parse(init.body as string) : undefined;
      requests.push({ method, url, body });
      if (url === "/api/v1/companies" && method === "POST")
        return { ok: true, status: 201, json: async () => researched };
      if (url === "/api/v1/companies/7?include_unverified=true")
        return {
          ok: true,
          status: 200,
          json: async () => ({ ...researched, facts: [...(researched.facts as any[]), ...extra] }),
        };
      if (url === "/api/v1/companies/7") return { ok: true, status: 200, json: async () => researched };
      throw new Error(`unexpected request ${method} ${url}`);
    }),
  );
  return requests;
}

async function research(domain = "acme.example") {
  fireEvent.change(screen.getByLabelText("Company domain"), { target: { value: domain } });
  fireEvent.click(screen.getByRole("button", { name: "Research" }));
}

test("researching a domain shows verified facts with a link to their source and the evidence", async () => {
  const requests = stubApi(company());
  render(<Companies />);

  await research();

  expect(await screen.findByText("Acme")).toBeTruthy();
  expect(requests[0]).toEqual({ method: "POST", url: "/api/v1/companies", body: { domain: "acme.example" } });
  expect(screen.getByText("2015")).toBeTruthy();
  expect(screen.getByText(/Founded in 2015 in Berlin/)).toBeTruthy();
  const link = screen.getByRole("link", { name: "https://acme.example/about" }) as HTMLAnchorElement;
  expect(link.href).toBe("https://acme.example/about");
});

test("unverified facts are hidden until the toggle is switched on", async () => {
  stubApi(company(), [unverifiedFact]);
  render(<Companies />);
  await research();
  await screen.findByText("Acme");

  expect(screen.queryByText("Invoicing for teams")).toBeNull();

  fireEvent.click(screen.getByLabelText(/Show unverified \(1\)/));
  expect(await screen.findByText("Invoicing for teams")).toBeTruthy();
  expect(screen.getByText("unverified")).toBeTruthy();

  fireEvent.click(screen.getByLabelText(/Show unverified/));
  await vi.waitFor(() => expect(screen.queryByText("Invoicing for teams")).toBeNull());
});

test("a company with little data is labelled low data", async () => {
  stubApi(company({ low_data: true }));
  render(<Companies />);
  await research();

  expect(await screen.findByText("low data")).toBeTruthy();
});

test("suggested contacts show a name and link only when one was found", async () => {
  stubApi(
    company({
      suggested_contacts: [
        { role: "CEO", name: "Jane Doe", public_url: "https://acme.example/team#jane", source_url: "https://acme.example/team" },
        { role: "Head of Sales", name: null, public_url: null, source_url: null },
      ],
    }),
  );
  render(<Companies />);
  await research();

  expect(await screen.findByText("Head of Sales")).toBeTruthy();
  const jane = screen.getByRole("link", { name: "Jane Doe" }) as HTMLAnchorElement;
  expect(jane.href).toBe("https://acme.example/team#jane");
  expect(screen.getByText("CEO")).toBeTruthy();
});

test("a research error is shown", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: false, status: 503, json: async () => ({ detail: "No language model is configured." }) })),
  );
  render(<Companies />);
  await research();

  expect((await screen.findByRole("alert")).textContent).toContain("No language model is configured.");
});
