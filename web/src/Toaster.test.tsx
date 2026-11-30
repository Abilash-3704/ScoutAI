import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, expect, test, vi } from "vitest";

import { ERROR_TOAST, Toaster } from "@/components/ui/sonner";

afterEach(() => {
  act(() => {
    toast.dismiss();
  });
  cleanup();
  vi.useRealTimers();
});

test("success, error and info toasts show their message", async () => {
  render(<Toaster />);
  act(() => {
    toast.success("It worked");
    toast.error("It broke", ERROR_TOAST);
    toast.info("FYI");
  });
  expect(await screen.findByText("It worked")).toBeTruthy();
  expect(screen.getByText("It broke")).toBeTruthy();
  expect(screen.getByText("FYI")).toBeTruthy();
});

test("errors stay longer than success toasts", async () => {
  expect(ERROR_TOAST.duration).toBe(6000);
  vi.useFakeTimers({ shouldAdvanceTime: true });
  render(<Toaster />);
  act(() => {
    toast.success("It worked");
    toast.error("It broke", ERROR_TOAST);
  });
  await screen.findByText("It worked");
  await act(async () => {
    vi.advanceTimersByTime(5000);
  });
  await waitFor(() => expect(screen.queryByText("It worked")).toBeNull(), { timeout: 2000 });
  expect(screen.getByText("It broke")).toBeTruthy();
});

test("the close button dismisses a toast immediately", async () => {
  render(<Toaster />);
  act(() => {
    toast.success("Closable");
  });
  await screen.findByText("Closable");
  fireEvent.click(screen.getByRole("button", { name: "Close toast" }));
  await waitFor(() => expect(screen.queryByText("Closable")).toBeNull());
});
