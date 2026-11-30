import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Profile } from "./Profile";
import { renderWithToaster } from "./testUtils";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const empty = { what_you_sell: "", who_it_helps: "", key_benefits: "", proof_points: "" };

function stubProfileApi(stored: Record<string, string>) {
  const puts: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url !== "/api/v1/profile") throw new Error(`unexpected request ${url}`);
      if (init?.method === "PUT") {
        stored = JSON.parse(init.body as string);
        puts.push(stored);
      }
      return { ok: true, status: 200, json: async () => stored };
    }),
  );
  return puts;
}

test("saved profile values are loaded into the form", async () => {
  stubProfileApi({ ...empty, what_you_sell: "Payroll software" });
  renderWithToaster(<Profile />);
  const field = (await screen.findByLabelText("What you sell")) as HTMLTextAreaElement;
  await vi.waitFor(() => expect(field.value).toBe("Payroll software"));
});

test("editing and saving sends the values, and they reload on next visit", async () => {
  const puts = stubProfileApi(empty);
  const first = renderWithToaster(<Profile />);
  fireEvent.change(await screen.findByLabelText("Proof points"), {
    target: { value: "Used by 200 teams" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
  expect(await screen.findByText("Profile saved", { exact: false })).toBeTruthy();
  expect(puts).toEqual([{ ...empty, proof_points: "Used by 200 teams" }]);

  first.unmount();
  renderWithToaster(<Profile />);
  const field = (await screen.findByLabelText("Proof points")) as HTMLTextAreaElement;
  await vi.waitFor(() => expect(field.value).toBe("Used by 200 teams"));
});
