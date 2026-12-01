import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { useCountUp } from "./motion";

function Count({ value }: { value: number }) {
  return <span data-testid="n">{useCountUp(value)}</span>;
}

const original = window.matchMedia;
const setReduced = (reduced: boolean) => {
  window.matchMedia = ((query: string) => ({ matches: reduced && query.includes("reduce"), media: query }) as MediaQueryList) as typeof window.matchMedia;
};

beforeEach(() => vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame", "performance"] }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  window.matchMedia = original;
});

test("with reduced motion a count is its final value at once", () => {
  setReduced(true);
  render(<Count value={42} />);
  expect(screen.getByTestId("n").textContent).toBe("42");
});

test("without reduced motion a count starts at 0 and lands exactly on its final value", () => {
  setReduced(false);
  render(<Count value={42} />);
  expect(screen.getByTestId("n").textContent).toBe("0");
  act(() => {
    vi.advanceTimersByTime(1000);
  });
  expect(screen.getByTestId("n").textContent).toBe("42");
});

test("a count that changes later moves on to the new value", () => {
  setReduced(false);
  const { rerender } = render(<Count value={10} />);
  act(() => {
    vi.advanceTimersByTime(1000);
  });
  rerender(<Count value={25} />);
  act(() => {
    vi.advanceTimersByTime(1000);
  });
  expect(screen.getByTestId("n").textContent).toBe("25");
});
