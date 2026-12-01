import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { FormEvent, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiTokens } from "./ApiTokens";
import { Integrations } from "./Integrations";
import { Field, PageHeader } from "./ui";

type Entry = { id: number; kind: "company" | "domain" | "industry"; value: string };

const KINDS: { kind: Entry["kind"]; heading: string; hint: string; note?: string }[] = [
  { kind: "company", heading: "Companies", hint: "acme.com" },
  { kind: "domain", heading: "Domains", hint: "competitor.com (also covers subdomains)" },
  { kind: "industry", heading: "Industries", hint: "gambling", note: "Only hides Companies we have already researched; a brand-new Company cannot be matched by industry until it is researched." },
];

/** Settings: the user's Exclusion lists. Discovery silently skips everything listed here. */
export function Settings() {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});

  useEffect(() => {
    fetch("/api/v1/exclusions")
      .then((r) => (r.ok ? r.json() : []))
      .then(setEntries)
      .catch(() => toast.error("Could not load your exclusion lists", ERROR_TOAST));
  }, [toast]);

  async function add(e: FormEvent, kind: string) {
    e.preventDefault();
    const r = await fetch("/api/v1/exclusions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, value: drafts[kind] ?? "" }),
    });
    const body = await r.json().catch(() => null);
    if (!r.ok) {
      toast.error(typeof body?.detail === "string" ? body.detail : "Could not add that entry", ERROR_TOAST);
      return;
    }
    setEntries((cur) => (cur.some((x) => x.id === body.id) ? cur : [...cur, body]));
    setDrafts((d) => ({ ...d, [kind]: "" }));
    toast.success(`Added ${body.value} to your exclusions`);
  }

  async function remove(id: number) {
    const r = await fetch(`/api/v1/exclusions/${id}`, { method: "DELETE" });
    if (r.ok) {
      setEntries((cur) => cur.filter((x) => x.id !== id));
      toast.success("Removed from your exclusions");
    } else toast.error("Could not remove that entry", ERROR_TOAST);
  }

  return (
    <section>
      <PageHeader title="Settings" />
      <p className="mb-6 text-sm text-ink-soft">
        Scout never shows these in new searches. Companies you dismiss as a competitor or existing
        customer are added to Domains automatically.
      </p>
      <div className="mt-4 flex flex-col gap-6">
        {KINDS.map(({ kind, heading, hint, note }) => (
          <Card key={kind}>
            <h3 className="mb-2 text-xl">{heading}</h3>
            {note && <p className="mb-2 text-sm text-ink-soft">{note}</p>}
            <ul className="mb-3 text-sm">
              {entries
                .filter((x) => x.kind === kind)
                .map((x) => (
                  <li key={x.id} className="flex items-center justify-between py-1">
                    <span>{x.value}</span>
                    <Button variant="ghost" className="h-8" onClick={() => remove(x.id)}>
                      Remove {x.value}
                    </Button>
                  </li>
                ))}
            </ul>
            <form onSubmit={(e) => add(e, kind)} className="flex items-end gap-3">
              <Field label={`Add to ${heading.toLowerCase()}`} className="flex-1">
                <Input
                  value={drafts[kind] ?? ""}
                  placeholder={hint}
                  onChange={(e) => setDrafts((d) => ({ ...d, [kind]: e.target.value }))}
                />
              </Field>
              <Button type="submit" disabled={!(drafts[kind] ?? "").trim()}>
                Add
              </Button>
            </form>
          </Card>
        ))}
        <Integrations />
        <ApiTokens />
      </div>
    </section>
  );
}
