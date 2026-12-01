import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { reducedMotion, stagger } from "./motion";

/** A label wrapping a control; the label text is the control's accessible name. */
export function Field({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <Label className={cn("flex-col items-stretch gap-1.5 leading-normal", className)}>
      {label}
      {children}
    </Label>
  );
}

/** Toggleable pill backed by a real checkbox, so it stays keyboard and screen-reader friendly. */
export function Chip({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <Label
      className={cn(
        "inline-flex cursor-pointer items-center rounded-[2px] border px-3.5 py-1.5 font-normal leading-normal transition-colors duration-[var(--dur-micro)] has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink/30",
        checked ? "border-ink bg-ink text-paper-hi" : "border-line bg-surface text-ink hover:border-ink",
      )}
    >
      <Checkbox className="sr-only" checked={checked} onCheckedChange={(c) => onChange(c === true)} />
      {label}
    </Label>
  );
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="mb-8 flex items-center justify-between border-b border-ink pb-4">
      <h1 className="text-4xl leading-none">{title}</h1>
      {children}
    </header>
  );
}

/** A pale placeholder block for content that is on its way. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn("skeleton h-4", className)} />;
}

/** A soft stand-in for a list while it loads; announces "Loading…" to screen readers. */
export function ListSkeleton({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div role="status" className={cn("flex flex-col gap-3", className)}>
      <span className="visually-hidden">Loading…</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} aria-hidden="true" className="rise flex flex-col gap-2 border-b border-line pb-3" style={stagger(i)}>
          <Skeleton className="w-1/3" />
          <Skeleton className="h-3 w-2/3" />
        </div>
      ))}
    </div>
  );
}

/** Content that eases open and shut instead of jumping. Starts open, without animating, under reduced motion. */
export function Collapse({ open, children }: { open: boolean; children: ReactNode }) {
  const [shown, setShown] = useState(() => open && reducedMotion());
  useEffect(() => {
    if (!open || reducedMotion()) return setShown(open);
    const frame = requestAnimationFrame(() => setShown(true));
    return () => cancelAnimationFrame(frame);
  }, [open]);
  return (
    <div className="collapse" data-open={shown}>
      <div>{children}</div>
    </div>
  );
}

/** A thin score bar (0-100) that fills from the left. */
export function ScoreBar({ value, index = 0, className }: { value: number; index?: number; className?: string }) {
  return (
    <div aria-hidden="true" className={cn("h-1 overflow-hidden rounded-[1px] bg-warm-deep", className)}>
      <div className="bar h-full bg-ink" style={{ width: `${Math.max(0, Math.min(100, value))}%`, ...stagger(index) }} />
    </div>
  );
}

export function Alert({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-field border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">
      {children}
    </p>
  );
}
