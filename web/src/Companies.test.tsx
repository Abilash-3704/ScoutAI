import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Companies } from "./Companies";
import { renderWithToaster } from "./testUtils";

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
  signals: [],
  open_roles: [],
  tech_stack: [],
  unverified_count: 1,
  pages: [],
  suggested_contacts: [],
  latest_match: null,
  ...over,
});

const unverifiedFact = fact({
  id: 2,
  kind: "description",
  value: "Invoicing for teams",
  state: "unverified",
  evidence: "Acme builds invoicing software",
});

function stubApi(
  researched: Record<string, unknown>,
  extra: Record<string, unknown>[] = [],
  dug?: Record<string, unknown> | number,
) {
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
      if (url === "/api/v1/companies/7/dig-deeper" && method === "POST" && dug !== undefined)
        return typeof dug === "number"
          ? { ok: false, status: dug, json: async () => ({ detail: "boom" }) }
          : { ok: true, status: 200, json: async () => dug };
      if (url === "/api/v1/companies/7") return { ok: true, status: 200, json: async () => researched };
      if (/^\/api\/v1\/facts\/\d+\/report$/.test(url) && method === "POST")
        return { ok: true, status: 201, json: async () => ({ id: 1 }) };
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
  renderWithToaster(<Companies />);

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
  renderWithToaster(<Companies />);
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
  renderWithToaster(<Companies />);
  await research();

  expect(await screen.findByText("low data")).toBeTruthy();
});

test("the most recent match is shown with its search query, ICP and scores", async () => {
  stubApi(
    company({
      latest_match: {
        query: "fintechs in Germany",
        icp_name: "DACH fintech",
        score: 88,
        fit_score: 80,
        timing_score: 100,
        explanation: "Located in Germany.",
      },
    }),
  );
  renderWithToaster(<Companies />);
  await research();

  expect(await screen.findByText("Score 88")).toBeTruthy();
  expect(screen.getByText(/fintechs in Germany/)).toBeTruthy();
  expect(screen.getByText(/using ICP DACH fintech/)).toBeTruthy();
  expect(screen.getByText("Located in Germany.")).toBeTruthy();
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
  renderWithToaster(<Companies />);
  await research();

  expect(await screen.findByText("Head of Sales")).toBeTruthy();
  const jane = screen.getByRole("link", { name: "Jane Doe" }) as HTMLAnchorElement;
  expect(jane.href).toBe("https://acme.example/team#jane");
  expect(screen.getByText("CEO")).toBeTruthy();
});

const signal = (over: Record<string, unknown> = {}) => ({
  id: 1,
  type: "funding",
  summary: "Series A of $10M",
  occurred_on: "2025-12-15",
  source_url: "https://acme.example/blog",
  evidence: "Acme raised a $10M Series A",
  state: "verified",
  confidence: 0.9,
  strength: "strong",
  recency: "recent",
  corroborations: [],
  ...over,
});

test("signals show a timeline with date, strength, recency, quote and source links", async () => {
  stubApi(
    company({
      signals: [
        signal({
          corroborations: [
            { fact_id: 9, source_url: "https://acme.example/press", evidence: "Acme closes Series A", confidence: 1 },
          ],
        }),
        signal({
          id: 2,
          type: "hiring",
          summary: "Hiring engineers",
          occurred_on: "2025-01-02",
          strength: "moderate",
          recency: "stale",
          evidence: "We are hiring engineers",
          source_url: "https://acme.example/careers",
        }),
      ],
    }),
  );
  renderWithToaster(<Companies />);
  await research();

  expect(await screen.findByText("Series A of $10M")).toBeTruthy();
  expect(screen.getByText("Funding")).toBeTruthy();
  expect(screen.getByText("2025-12-15")).toBeTruthy();
  expect(screen.getByText("strong")).toBeTruthy();
  expect(screen.getByText("recent")).toBeTruthy();
  expect(screen.getByText("moderate")).toBeTruthy();
  expect(screen.getByText("stale")).toBeTruthy();
  expect(screen.getByText(/Acme raised a \$10M Series A/)).toBeTruthy();
  const blog = screen.getByRole("link", { name: "https://acme.example/blog" }) as HTMLAnchorElement;
  expect(blog.href).toBe("https://acme.example/blog");
  expect(screen.getByText("Also reported by")).toBeTruthy();
  expect(screen.getByRole("link", { name: "https://acme.example/press" })).toBeTruthy();
});

test("without signals the timeline says so", async () => {
  stubApi(company());
  renderWithToaster(<Companies />);
  await research();

  expect(await screen.findByText("No verified signals yet.")).toBeTruthy();
});

test("a research error is shown", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: false, status: 503, json: async () => ({ detail: "No language model is configured." }) })),
  );
  renderWithToaster(<Companies />);
  await research();

  expect(await screen.findByText("No language model is configured.", { exact: false })).toBeTruthy();
});

test("open roles and tech stack are shown with their sources", async () => {
  stubApi(
    company({
      open_roles: [
        {
          id: 11,
          title: "Senior Backend Engineer",
          location: "Berlin",
          posting_url: "https://boards.greenhouse.io/acme/jobs/1",
          source_url: "https://boards.greenhouse.io/acme",
          evidence: "Senior Backend Engineer \u2014 Berlin \u2014 https://boards.greenhouse.io/acme/jobs/1",
          state: "verified",
        },
      ],
      tech_stack: [
        {
          id: 12,
          name: "Stripe",
          source_url: "https://acme.example/#tech-stack",
          evidence: "https://js.stripe.com/v3/",
          state: "verified",
        },
      ],
    }),
  );
  renderWithToaster(<Companies />);

  await research();

  expect(await screen.findByText("Hiring")).toBeTruthy();
  const role = screen.getByRole("link", { name: "Senior Backend Engineer" });
  expect(role.getAttribute("href")).toBe("https://boards.greenhouse.io/acme/jobs/1");
  expect(screen.getByText("Berlin")).toBeTruthy();
  expect(screen.getByText("https://boards.greenhouse.io/acme").getAttribute("href")).toBe(
    "https://boards.greenhouse.io/acme",
  );
  expect(screen.getByText("Tech stack")).toBeTruthy();
  expect(screen.getByText("Stripe")).toBeTruthy();
  expect(screen.getByText(/js\.stripe\.com\/v3/)).toBeTruthy();
  expect(screen.getByText("https://acme.example/#tech-stack")).toBeTruthy();
});

test("a company without open roles or detected tech shows neither section", async () => {
  stubApi(company());
  renderWithToaster(<Companies />);

  await research();

  await screen.findByText("Acme");
  expect(screen.queryByText("Hiring")).toBeNull();
  expect(screen.queryByText("Tech stack")).toBeNull();
});

test("a fact can be reported as wrong without it changing on screen", async () => {
  const requests = stubApi(company());
  renderWithToaster(<Companies />);
  await research();
  await screen.findByText("Acme");

  fireEvent.click(screen.getByRole("button", { name: "Report wrong fact: 2015" }));

  expect(await screen.findByText("Thanks, we recorded your report")).toBeTruthy();
  expect(requests[requests.length - 1]).toMatchObject({ method: "POST", url: "/api/v1/facts/1/report" });
  expect(screen.getByText("2015")).toBeTruthy(); // the Fact is still shown
});

test("dig deeper asks for fresh research and shows the new facts", async () => {
  const requests = stubApi(
    company(),
    [],
    company({ facts: [fact(), fact({ id: 3, kind: "size_estimate", value: "200 customers" })] }),
  );
  renderWithToaster(<Companies />);
  await research();
  await screen.findByText("Acme");
  expect(screen.queryByText("200 customers")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Dig deeper" }));

  expect(await screen.findByText("200 customers")).toBeTruthy();
  expect(requests.some((r) => r.method === "POST" && r.url === "/api/v1/companies/7/dig-deeper")).toBe(true);
});

test("a failed dig deeper keeps what was shown and toasts an error", async () => {
  stubApi(company(), [], 502);
  renderWithToaster(<Companies />);
  await research();
  await screen.findByText("Acme");

  fireEvent.click(screen.getByRole("button", { name: "Dig deeper" }));

  expect(await screen.findByText("boom")).toBeTruthy();
  expect(screen.getByText("2015")).toBeTruthy();
});
