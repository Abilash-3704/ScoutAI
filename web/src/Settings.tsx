import { FormEvent, useEffect, useState } from "react";

import { Alert, Button, Card, Field, Input, PageHeader } from "./ui";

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
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/v1/exclusions")
      .then((r) => (r.ok ? r.json() : []))
      .then(setEntries)
      .catch(() => setError("Could not load your exclusion lists"));
  }, []);

  async function add(e: FormEvent, kind: string) {
    e.preventDefault();
    setError(null);
    const r = await fetch("/api/v1/exclusions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, value: drafts[kind] ?? "" }),
    });
    const body = await r.json().catch(() => null);
    if (!r.ok) {
      setError(typeof body?.detail === "string" ? body.detail : "Could not add that entry");
      return;
    }
    setEntries((cur) => (cur.some((x) => x.id === body.id) ? cur : [...cur, body]));
    setDrafts((d) => ({ ...d, [kind]: "" }));
  }

  async function remove(id: number) {
    const r = await fetch(`/api/v1/exclusions/${id}`, { method: "DELETE" });
    if (r.ok) setEntries((cur) => cur.filter((x) => x.id !== id));
    else setError("Could not remove that entry");
  }

  return (
    <section>
      <PageHeader title="Settings" />
      <p className="mb-6 text-sm text-ink-soft">
        Scout never shows these in new searches. Companies you dismiss as a competitor or existing
        customer are added to Domains automatically.
      </p>
      {error && <Alert>{error}</Alert>}
      <div className="mt-4 flex flex-col gap-6">
        {KINDS.map(({ kind, heading, hint, note }) => (
          <Card key={kind}>
            <h3 className="mb-2 text-base font-bold">{heading}</h3>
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
      </div>
    </section>
  );
}
