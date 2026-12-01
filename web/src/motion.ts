import { useEffect, useState } from "react";
import type { CSSProperties } from "react";

/** True when the user asked for no movement. Read at call time, so a changed setting applies at once. */
export function reducedMotion(): boolean {
  return typeof window === "undefined" || !window.matchMedia || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Style that sets a list item's place in a staggered reveal (see `.rise` in motion.css, capped at a few steps). */
export const stagger = (i: number) => ({ "--i": i }) as CSSProperties;

const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);

/**
 * A number that counts up from 0 to `target` (or from its previous value when `target` changes).
 * Lands exactly on `target`; with reduced motion it is `target` from the first render.
 */
export function useCountUp(target: number, duration = 400): number {
  const [shown, setShown] = useState(() => (reducedMotion() ? target : 0));

  useEffect(() => {
    if (reducedMotion() || typeof requestAnimationFrame !== "function") {
      setShown(target);
      return;
    }
    let frame = 0;
    let start: number | null = null;
    let from = 0;
    setShown((current) => {
      from = current;
      return current;
    });
    const step = (now: number) => {
      start ??= now;
      const t = Math.min(1, (now - start) / duration);
      setShown(t === 1 ? target : Math.round(from + (target - from) * easeOut(t)));
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target, duration]);

  return shown;
}
