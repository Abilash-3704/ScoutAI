import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { TOAST_DURATION_MS, ToastProvider, useToast } from "./Toast";

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function Buttons() {
  const toast = useToast();
  return (
    <>
      <button onClick={() => toast.success("It worked")}>ok</button>
      <button onClick={() => toast.error("It broke")}>bad</button>
      <button onClick={() => toast.info("FYI")}>fyi</button>
    </>
  );
}

const setup = () =>
  render(
    <ToastProvider>
      <Buttons />
    </ToastProvider>,
  );

test("success and info toasts are status messages, errors are alerts", () => {
  setup();
  fireEvent.click(screen.getByText("ok"));
  fireEvent.click(screen.getByText("fyi"));
  fireEvent.click(screen.getByText("bad"));
  const statuses = screen.getAllByRole("status").map((n) => n.textContent);
  expect(statuses).toHaveLength(2);
  expect(statuses[0]).toContain("It worked");
  expect(statuses[1]).toContain("FYI");
  expect(screen.getByRole("alert").textContent).toContain("It broke");
});

test("toasts dismiss themselves, errors after a longer wait", () => {
  setup();
  fireEvent.click(screen.getByText("ok"));
  fireEvent.click(screen.getByText("bad"));
  act(() => vi.advanceTimersByTime(TOAST_DURATION_MS.success));
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByRole("alert")).toBeTruthy();
  act(() => vi.advanceTimersByTime(TOAST_DURATION_MS.error - TOAST_DURATION_MS.success));
  expect(screen.queryByRole("alert")).toBeNull();
});

test("the close button dismisses a toast immediately", () => {
  setup();
  fireEvent.click(screen.getByText("bad"));
  fireEvent.click(screen.getByRole("button", { name: "Dismiss notification" }));
  expect(screen.queryByRole("alert")).toBeNull();
});

test("toasts stack", () => {
  setup();
  fireEvent.click(screen.getByText("ok"));
  fireEvent.click(screen.getByText("ok"));
  expect(screen.getAllByRole("status")).toHaveLength(2);
});
