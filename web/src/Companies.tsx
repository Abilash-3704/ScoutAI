import { FormEvent, useState } from "react";

import { Alert, Badge, Button, Card, Field, Input, PageHeader } from "./ui";

type Fact = {
  id: number;
  kind: string;
  value: string;
  source_url: string;
  evidence: string;
  state: "verified" | "unverified";
};

type Contact = { role: string; name: string | null; public_url: string | null; source_url: string | null };

type Company = {
  id: number;
  domain: string;
  name: string | null;
  low_data: boolean;
  facts: Fact[];
  unverified_count: number;
  suggested_contacts: Contact[];
};

const KIND_LABELS: Record<string, string> = {
  description: "Description",
  products: "Products",
  target_customers: "Target customers",
  location: "Location",
  size_estimate: "Size estimate",
  founding_year: "Founded",
  leadership: "Leadership",
};

const safeHref = (url: string) => (/^https?:\/\//i.test(url) ? url : undefined);

function FactRow({ fact }: { fact: Fact }) {
  return (
    <li className="border-b border-line py-3 last:border-b-0">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium uppercase tracking-wide text-ink-soft">
          {KIND_LABELS[fact.kind] ?? fact.kind}
        </span>
        {fact.state === "unverified" && <Badge>unverified</Badge>}
      </div>
      <p className="mt-0.5 text-sm font-medium">{fact.value}</p>
      <blockquote className="mt-1 border-l-2 border-line pl-3 text-sm text-ink-soft">
        &ldquo;{fact.evidence}&rdquo;
      </blockquote>
      <a
        className="mt-1 inline-block break-all text-xs text-ink-soft underline"
        href={safeHref(fact.source_url)}
        target="_blank"
        rel="noreferrer"
      >
        {fact.source_url}
      </a>
    </li>
  );
}

export function Companies() {
  const [domain, setDomain] = useState("");
  const [company, setCompany] = useState<Company | null>(null);
  const [showUnverified, setShowUnverified] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function research(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    setShowUnverified(false);
    try {
      const r = await fetch("/api/v1/companies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ domain }),
      });
      const body = await r.json().catch(() => null);
      if (!r.ok) {
        setCompany(null);
        setError(typeof body?.detail === "string" ? body.detail : "Research failed; try again");
        return;
      }
      setCompany(body as Company);
    } catch {
      setCompany(null);
      setError("Could not reach the server; try again");
    } finally {
      setBusy(false);
    }
  }

  async function toggleUnverified(checked: boolean) {
    if (!company) return;
    setShowUnverified(checked);
    const r = await fetch(`/api/v1/companies/${company.id}${checked ? "?include_unverified=true" : ""}`);
    if (r.ok) setCompany((await r.json()) as Company);
    else setError("Could not reload facts");
  }

  return (
    <section>
      <PageHeader title="Companies" />
      <form onSubmit={research} className="mb-8 flex items-end gap-3">
        <Field label="Company domain" className="flex-1">
          <Input value={domain} placeholder="acme.com" onChange={(e) => setDomain(e.target.value)} />
        </Field>
        <Button type="submit" disabled={busy || !domain.trim()}>
          {busy ? "Researching..." : "Research"}
        </Button>
      </form>
      {error && <Alert>{error}</Alert>}
      {company && (
        <div className="flex flex-col gap-6">
          <div className="flex items-center gap-3">
            <h2 className="text-xl">{company.name ?? company.domain}</h2>
            <span className="text-sm text-ink-soft">{company.domain}</span>
            {company.low_data && <Badge>low data</Badge>}
          </div>
          <Card>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-base font-bold">Profile</h3>
              <label className="flex items-center gap-2 text-sm text-ink-soft">
                <input
                  type="checkbox"
                  className="size-4 accent-ink"
                  checked={showUnverified}
                  onChange={(e) => toggleUnverified(e.target.checked)}
                />
                Show unverified ({company.unverified_count})
              </label>
            </div>
            {company.facts.length === 0 ? (
              <p className="text-sm text-ink-soft">No verified facts yet.</p>
            ) : (
              <ul>
                {company.facts.map((f) => (
                  <FactRow key={f.id} fact={f} />
                ))}
              </ul>
            )}
          </Card>
          {company.suggested_contacts.length > 0 && (
            <Card>
              <h3 className="mb-2 text-base font-bold">Suggested contacts</h3>
              <ul className="flex flex-col gap-2 text-sm">
                {company.suggested_contacts.map((c, i) => (
                  <li key={i} className="flex items-center gap-2">
                    <span className="font-medium">{c.role}</span>
                    {c.name &&
                      (c.public_url && safeHref(c.public_url) ? (
                        <a className="underline" href={c.public_url} target="_blank" rel="noreferrer">
                          {c.name}
                        </a>
                      ) : (
                        <span>{c.name}</span>
                      ))}
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      )}
    </section>
  );
}
