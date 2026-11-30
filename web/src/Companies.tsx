import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { FormEvent, useEffect, useState } from "react";

import { AccountPanel } from "./AccountPanel";
import { DraftPanel } from "./DraftPanel";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Field, PageHeader } from "./ui";

type Fact = {
  id: number;
  kind: string;
  value: string;
  source_url: string;
  evidence: string;
  state: "verified" | "unverified";
};

type Signal = {
  id: number;
  fact_id: number; // the Signal's primary Fact, which a report is filed against
  type: string;
  summary: string;
  occurred_on: string;
  source_url: string;
  evidence: string;
  state: "verified" | "unverified";
  strength: "strong" | "moderate" | "weak";
  recency: "recent" | "stale";
  corroborations: { fact_id: number; source_url: string; evidence: string }[];
};

const SIGNAL_LABELS: Record<string, string> = {
  funding: "Funding",
  hiring: "Hiring",
  launch: "Launch",
  leadership_change: "Leadership change",
  expansion: "Expansion",
  partnership: "Partnership",
  tech_change: "Tech change",
  award_event: "Award / event",
};

type OpenRole = {
  id: number;
  title: string;
  location: string;
  posting_url: string;
  source_url: string;
  evidence: string;
};

type Tech = { id: number; name: string; source_url: string; evidence: string };

type Contact = { role: string; name: string | null; public_url: string | null; source_url: string | null };

type LatestMatch = {
  query: string;
  icp_name: string | null;
  score: number;
  fit_score: number;
  timing_score: number;
  explanation: string;
};

type Company = {
  latest_match: LatestMatch | null;
  id: number;
  domain: string;
  name: string | null;
  low_data: boolean;
  facts: Fact[];
  signals: Signal[];
  open_roles: OpenRole[];
  tech_stack: Tech[];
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
  stage: "Stage",
};

const safeHref = (url: string) => (/^https?:\/\//i.test(url) ? url : undefined);

/** Tell us a shown Fact is wrong. It is recorded and counted on the Evaluation page; the Fact stays as it is. */
function ReportButton({ factId, label }: { factId: number; label: string }) {
  const [sending, setSending] = useState(false);

  async function report() {
    setSending(true);
    try {
      const r = await fetch(`/api/v1/facts/${factId}/reports`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (r.ok) toast.success("Thanks, we recorded your report");
      else toast.error("Could not send your report", ERROR_TOAST);
    } catch {
      toast.error("Could not send your report", ERROR_TOAST);
    } finally {
      setSending(false);
    }
  }

  return (
    <Button
      variant="ghost"
      className="mt-1 h-auto px-0 py-0 text-xs text-ink-soft underline"
      disabled={sending}
      aria-label={`Report wrong fact: ${label}`}
      onClick={report}
    >
      Report wrong fact
    </Button>
  );
}

function FactRow({ fact }: { fact: Fact }) {
  return (
    <li className="border-b border-line py-3 last:border-b-0">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium uppercase tracking-wide text-ink-soft">
          {KIND_LABELS[fact.kind] ?? fact.kind}
        </span>
        {fact.state === "unverified" && <Badge variant="secondary">unverified</Badge>}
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
      <div>
        <ReportButton factId={fact.id} label={fact.value} />
      </div>
    </li>
  );
}

function SourceLink({ url }: { url: string }) {
  return (
    <a
      className="inline-block break-all text-xs text-ink-soft underline"
      href={safeHref(url)}
      target="_blank"
      rel="noreferrer"
    >
      {url}
    </a>
  );
}

function SignalRow({ signal }: { signal: Signal }) {
  return (
    <li className="border-b border-line py-3 last:border-b-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-ink-soft">{signal.occurred_on}</span>
        <span className="text-xs font-medium uppercase tracking-wide text-ink-soft">
          {SIGNAL_LABELS[signal.type] ?? signal.type}
        </span>
        <Badge variant="secondary">{signal.strength}</Badge>
        <Badge variant="secondary">{signal.recency}</Badge>
        {signal.state === "unverified" && <Badge variant="secondary">unverified</Badge>}
      </div>
      <p className="mt-0.5 text-sm font-medium">{signal.summary}</p>
      <blockquote className="mt-1 border-l-2 border-line pl-3 text-sm text-ink-soft">
        &ldquo;{signal.evidence}&rdquo;
      </blockquote>
      <SourceLink url={signal.source_url} />
      <div>
        <ReportButton factId={signal.fact_id} label={signal.summary} />
      </div>
      {signal.corroborations.length > 0 && (
        <div className="mt-1 text-xs text-ink-soft">
          <span>Also reported by</span>
          <ul>
            {signal.corroborations.map((c) => (
              <li key={c.fact_id}>
                <SourceLink url={c.source_url} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </li>
  );
}

function OpenRoleRow({ role }: { role: OpenRole }) {
  return (
    <li className="border-b border-line py-3 last:border-b-0">
      <div className="flex flex-wrap items-center gap-2">
        {safeHref(role.posting_url) ? (
          <a className="text-sm font-medium underline" href={role.posting_url} target="_blank" rel="noreferrer">
            {role.title}
          </a>
        ) : (
          <span className="text-sm font-medium">{role.title}</span>
        )}
        {role.location && <span className="text-sm text-ink-soft">{role.location}</span>}
      </div>
    </li>
  );
}

function TechRow({ tech }: { tech: Tech }) {
  return (
    <li className="border-b border-line py-3 last:border-b-0">
      <p className="text-sm font-medium">{tech.name}</p>
      <blockquote className="mt-1 break-all border-l-2 border-line pl-3 text-sm text-ink-soft">
        &ldquo;{tech.evidence}&rdquo;
      </blockquote>
      <SourceLink url={tech.source_url} />
    </li>
  );
}

export function Companies({ openId }: { openId?: number }) {
  const [domain, setDomain] = useState("");
  const [company, setCompany] = useState<Company | null>(null);
  const [showUnverified, setShowUnverified] = useState(false);
  const [busy, setBusy] = useState(false);

  async function research(e: FormEvent) {
    e.preventDefault();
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
        toast.error(typeof body?.detail === "string" ? body.detail : "Research failed; try again", ERROR_TOAST);
        return;
      }
      setCompany(body as Company);
    } catch {
      setCompany(null);
      toast.error("Could not reach the server; try again", ERROR_TOAST);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (openId === undefined) return;
    let current = true;
    fetch(`/api/v1/companies/${openId}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((body: Company) => current && setCompany(body))
      .catch(() => current && toast.error("Could not open that company", ERROR_TOAST));
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openId]);

  async function toggleUnverified(checked: boolean) {
    if (!company) return;
    setShowUnverified(checked);
    const r = await fetch(`/api/v1/companies/${company.id}${checked ? "?include_unverified=true" : ""}`);
    if (r.ok) setCompany((await r.json()) as Company);
    else toast.error("Could not reload facts", ERROR_TOAST);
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
      {company && (
        <div className="flex flex-col gap-6">
          <div className="flex items-center gap-3">
            <h2 className="text-xl">{company.name ?? company.domain}</h2>
            <span className="text-sm text-ink-soft">{company.domain}</span>
            {company.low_data && <Badge variant="secondary">low data</Badge>}
          </div>
          {company.latest_match && (
            <Card>
              <h3 className="mb-1 text-base font-bold">Most recent match</h3>
              <p className="text-sm text-ink-soft">
                From the search "{company.latest_match.query}"
                {company.latest_match.icp_name && ` using ICP ${company.latest_match.icp_name}`}
              </p>
              <p className="mt-2 text-sm">
                <strong>Score {company.latest_match.score}</strong>
                <span className="text-ink-soft">
                  {" "}
                  · Fit {company.latest_match.fit_score} · Timing {company.latest_match.timing_score}
                </span>
              </p>
              <p className="mt-1 text-sm text-ink-soft">{company.latest_match.explanation}</p>
            </Card>
          )}
          <AccountPanel companyId={company.id} />
          <DraftPanel key={company.id} companyId={company.id} />
          <Card>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-base font-bold">Profile</h3>
              <Label className="gap-2 font-normal text-ink-soft">
                <Checkbox checked={showUnverified} onCheckedChange={(c) => toggleUnverified(c === true)} />
                Show unverified ({company.unverified_count})
              </Label>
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
          <Card>
            <h3 className="mb-2 text-base font-bold">Signals</h3>
            {company.signals.length === 0 ? (
              <p className="text-sm text-ink-soft">No verified signals yet.</p>
            ) : (
              <ul>
                {company.signals.map((s) => (
                  <SignalRow key={s.id} signal={s} />
                ))}
              </ul>
            )}
          </Card>
          {company.open_roles.length > 0 && (
            <Card>
              <h3 className="mb-2 text-base font-bold">Hiring</h3>
              <ul>
                {company.open_roles.map((r) => (
                  <OpenRoleRow key={r.id} role={r} />
                ))}
              </ul>
              <div className="mt-2">
                <span className="text-xs text-ink-soft">Source </span>
                <SourceLink url={company.open_roles[0].source_url} />
              </div>
            </Card>
          )}
          {company.tech_stack.length > 0 && (
            <Card>
              <h3 className="mb-2 text-base font-bold">Tech stack</h3>
              <ul>
                {company.tech_stack.map((t) => (
                  <TechRow key={t.id} tech={t} />
                ))}
              </ul>
            </Card>
          )}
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
