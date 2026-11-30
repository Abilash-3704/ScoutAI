import type { ReactNode } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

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
        "inline-flex cursor-pointer items-center rounded-[2px] border px-3.5 py-1.5 font-normal leading-normal transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink/30",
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

export function Alert({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded-field border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">
      {children}
    </p>
  );
}
