import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Icps } from "./Icps";
import { renderWithToasts } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const parsed = {
  location: ["Germany"],
  industry: ["fintech"],
  size: "50-200 employees",
  stage: ["Series A"],
  tech: ["Python"],
  signals: ["hiring", "funding"],
};

const icp = (over: Record<string, unknown> = {}) => ({
  id: 1,
  name: "DACH fintech",
  description: "Series A fintechs in Germany",
  filters: parsed,
  fit_weight: 60,
  timing_weight: 40,
  ...over,
});

type Req = { method: string; url: string; body?: any };

function stubIcpApi(initial: any[], post?: { status: number; body: unknown }) {
  let stored = [...initial];
  const requests: Req[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body = init?.body ? JSON.parse(init.body as string) : undefined;
      requests.push({ method, url, body });
      if (url === "/api/v1/icps" && method === "GET")
        return { ok: true, status: 200, json: async () => stored };
      if (url === "/api/v1/icps" && method === "POST") {
        const res = post ?? { status: 201, body: icp() };
        if (res.status < 400) stored = [...stored, res.body];
        return { ok: res.status < 400, status: res.status, json: async () => res.body };
      }
      const m = url.match(/^\/api\/v1\/icps\/(\d+)$/);
      if (m && method === "PUT") {
        const updated = { ...stored.find((i) => i.id === Number(m[1])), ...body };
        stored = stored.map((i) => (i.id === updated.id ? updated : i));
        return { ok: true, status: 200, json: async () => updated };
      }
      if (m && method === "DELETE") {
        stored = stored.filter((i) => i.id !== Number(m[1]));
        return { ok: true, status: 204, json: async () => null };
      }
      throw new Error(`unexpected request ${method} ${url}`);
    }),
  );
  return requests;
}

async function createFromEnglish() {
  fireEvent.change(await screen.findByLabelText("ICP name"), { target: { value: "DACH fintech" } });
  fireEvent.change(screen.getByLabelText("Describe your ideal customer"), {
    target: { value: "Series A fintechs in Germany" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create ICP" }));
}

test("creating an ICP sends the plain English and shows the parsed filters for confirmation", async () => {
  const requests = stubIcpApi([]);
  renderWithToasts(<Icps />);

  await createFromEnglish();

  expect(await screen.findByText("Confirm the parsed filters")).toBeTruthy();
  expect(requests.find((r) => r.method === "POST")!.body).toEqual({
    name: "DACH fintech",
    description: "Series A fintechs in Germany",
  });
  expect((screen.getByLabelText("Location") as HTMLInputElement).value).toBe("Germany");
  expect((screen.getByLabelText("Industry") as HTMLInputElement).value).toBe("fintech");
  expect((screen.getByLabelText("Size") as HTMLInputElement).value).toBe("50-200 employees");
  expect((screen.getByLabelText("Stage") as HTMLInputElement).value).toBe("Series A");
  expect((screen.getByLabelText("Tech") as HTMLInputElement).value).toBe("Python");
  expect((screen.getByLabelText("hiring") as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText("funding") as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText("launch") as HTMLInputElement).checked).toBe(false);
  expect((screen.getByLabelText("Fit weight") as HTMLInputElement).value).toBe("60");
  expect((screen.getByLabelText("Timing weight") as HTMLInputElement).value).toBe("40");
});

test("an API error on create (e.g. no API key configured) is shown to the user", async () => {
  stubIcpApi([], { status: 503, body: { detail: "No language model is configured. Set ANTHROPIC_API_KEY" } });
  renderWithToasts(<Icps />);

  await createFromEnglish();

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("ANTHROPIC_API_KEY");
});

test("edited filters and weights are saved with a PUT", async () => {
  const requests = stubIcpApi([icp()]);
  renderWithToasts(<Icps />);
  fireEvent.click(await screen.findByRole("button", { name: "Edit DACH fintech" }));

  fireEvent.change(screen.getByLabelText("Stage"), { target: { value: "Series B, Seed" } });
  fireEvent.change(screen.getByLabelText("Tech"), { target: { value: "" } });
  fireEvent.click(screen.getByLabelText("launch"));
  fireEvent.click(screen.getByLabelText("hiring"));
  fireEvent.change(screen.getByLabelText("Fit weight"), { target: { value: "30" } });
  fireEvent.change(screen.getByLabelText("Timing weight"), { target: { value: "70" } });
  fireEvent.click(screen.getByRole("button", { name: "Save ICP" }));

  expect((await screen.findByRole("status")).textContent).toContain("ICP saved");
  const put = requests.find((r) => r.method === "PUT")!;
  expect(put.url).toBe("/api/v1/icps/1");
  expect(put.body).toEqual({
    name: "DACH fintech",
    filters: { ...parsed, stage: ["Series B", "Seed"], tech: [], signals: ["funding", "launch"] },
    fit_weight: 30,
    timing_weight: 70,
  });
});

test("weights that do not add up to 100 block saving", async () => {
  const requests = stubIcpApi([icp()]);
  renderWithToasts(<Icps />);
  fireEvent.click(await screen.findByRole("button", { name: "Edit DACH fintech" }));

  fireEvent.change(screen.getByLabelText("Fit weight"), { target: { value: "80" } });

  expect(screen.getByText("Fit and timing weights must add up to 100 (now 120)")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Save ICP" }) as HTMLButtonElement).disabled).toBe(true);
  expect(requests.some((r) => r.method === "PUT")).toBe(false);
});

test("ICPs are listed and can be deleted", async () => {
  const requests = stubIcpApi([icp(), icp({ id: 2, name: "US devtools" })]);
  renderWithToasts(<Icps />);
  const list = await screen.findByRole("list", { name: "Your ICPs" });
  expect(within(list).getByText("US devtools")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Delete US devtools" }));

  await vi.waitFor(() => expect(screen.queryByText("US devtools")).toBeNull());
  expect(screen.getByText("DACH fintech")).toBeTruthy();
  expect(requests.find((r) => r.method === "DELETE")!.url).toBe("/api/v1/icps/2");
});
