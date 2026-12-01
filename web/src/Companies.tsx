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
import { stagger } from "./motion";
import { Field, PageHeader, ScoreBar } from "./ui";

import type { Company, Fact, OpenRole, Signal, Tech } from "./api";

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
      const r = await fetch(`/api/v1/facts/${factId}/report`, { method: "POST" });
      if (r.ok) toast.success("Thanks, we recorded your report");
      else toast.error("Could not send your report", ERROR_TOAST);
    } catch {
      toast.error("Could not send your report", ERROR_TOAST);
    } finally {
      setSending(false);
    }
  }

  return (
    <div>
      <Button
        variant="ghost"
        className="mt-1 h-auto px-0 py-0 text-xs text-ink-soft underline"
        disabled={sending}
        aria-label={`Report wrong fact: ${label}`}
        onClick={report}
      >
        Report wrong fact
      </Button>
    </div>
  );
}

function FactRow({ fact, index }: { fact: Fact; index: number }) {
  return (
    <li style={stagger(index)} className="rise border-b border-line py-3 last:border-b-0">
      <div className="flex items-center gap-2">
        <span className="text-sm text-ink-soft">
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
      <ReportButton factId={fact.id} label={fact.value} />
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

function SignalRow({ signal, index }: { signal: Signal; index: number }) {
  return (
    <li style={stagger(index)} className="rise border-b border-line py-3 last:border-b-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-ink-soft">{signal.occurred_on}</span>
        <span className="text-sm text-ink-soft">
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
      <ReportButton factId={signal.fact_id} label={signal.summary} />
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

export function Companies({ openId, openRequest }: { openId?: number; openRequest?: number }) {
  const [domain, setDomain] = useState("");
  const [company, setCompany] = useState<Company | null>(null);
  const [showUnverified, setShowUnverified] = useState(false);
  const [busy, setBusy] = useState(false);
  const [digging, setDigging] = useState(false);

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
  }, [openId, openRequest]);

  async function digDeeper() {
    if (!company) return;
    setDigging(true);
    try {
      const r = await fetch(`/api/v1/companies/${company.id}/dig-deeper`, { method: "POST" });
      const body = await r.json().catch(() => null);
      if (!r.ok) {
        toast.error(typeof body?.detail === "string" ? body.detail : "Could not dig deeper; try again", ERROR_TOAST);
        return;
      }
      setShowUnverified(false);
      setCompany(body as Company);
      toast.success("Fresh research is in");
    } catch {
      toast.error("Could not reach the server; try again", ERROR_TOAST);
    } finally {
      setDigging(false);
    }
  }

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
          <div className="rise flex items-center gap-3">
            <h2 className="text-xl">{company.name ?? company.domain}</h2>
            <span className="text-sm text-ink-soft">{company.domain}</span>
            {company.low_data && <Badge variant="secondary">low data</Badge>}
            <Button type="button" variant="outline" className="ml-auto" disabled={digging} onClick={digDeeper}>
              {digging ? "Digging..." : "Dig deeper"}
            </Button>
          </div>
          {company.latest_match && (
            <Card className="rise" style={stagger(1)}>
              <h3 className="mb-1 text-xl">Most recent match</h3>
              <p className="text-sm text-ink-soft">
                From the search "{company.latest_match.query}"
                {company.latest_match.icp_name && ` using ICP ${company.latest_match.icp_name}`}
              </p>
              <p className="mt-2 text-sm">
                <strong>Score {company.latest_match.score}</strong>
                <span className="ml-3 text-ink-soft">Fit {company.latest_match.fit_score}</span>
<span className="ml-3 text-ink-soft">Timing {company.latest_match.timing_score}</span>
              </p>
              <ScoreBar value={company.latest_match.score} className="mt-3" />
              <p className="mt-2 text-sm text-ink-soft">{company.latest_match.explanation}</p>
            </Card>
          )}
          <AccountPanel companyId={company.id} />
          <DraftPanel key={company.id} companyId={company.id} />
          <Card className="rise" style={stagger(3)}>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-xl">Profile</h3>
              <Label className="gap-2 font-normal text-ink-soft">
                <Checkbox checked={showUnverified} onCheckedChange={(c) => toggleUnverified(c === true)} />
                Show unverified ({company.unverified_count})
              </Label>
            </div>
            {company.facts.length === 0 ? (
              <p className="text-sm text-ink-soft">No verified facts yet.</p>
            ) : (
              <ul>
                {company.facts.map((f, i) => (
                  <FactRow key={f.id} fact={f} index={i} />
                ))}
              </ul>
            )}
          </Card>
          <Card className="rise" style={stagger(4)}>
            <h3 className="mb-2 text-xl">Signals</h3>
            {company.signals.length === 0 ? (
              <p className="text-sm text-ink-soft">No verified signals yet.</p>
            ) : (
              <ul>
                {company.signals.map((s, i) => (
                  <SignalRow key={s.id} signal={s} index={i} />
                ))}
              </ul>
            )}
          </Card>
          {company.open_roles.length > 0 && (
            <Card>
              <h3 className="mb-2 text-xl">Hiring</h3>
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
              <h3 className="mb-2 text-xl">Tech stack</h3>
              <ul>
                {company.tech_stack.map((t) => (
                  <TechRow key={t.id} tech={t} />
                ))}
              </ul>
            </Card>
          )}
          {company.suggested_contacts.length > 0 && (
            <Card>
              <h3 className="mb-2 text-xl">Suggested contacts</h3>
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
