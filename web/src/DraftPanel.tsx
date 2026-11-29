import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { useToast } from "./Toast";
import { Badge, Button, Card, Field, Input } from "./ui";

type Claim = { text: string; source: string; fact_id: number | null; mapped: boolean };
type DraftFact = { id: number; kind: string; value: string; source_url: string; evidence: string };
type Draft = {
  id: number;
  contact_role: string;
  subject: string;
  body: string;
  claim_check: { status: string; rewritten: boolean; claims: Claim[] };
  facts: DraftFact[];
};

function claimTitle(claim: Claim, facts: DraftFact[]) {
  if (!claim.mapped) return "No verified Fact supports this claim";
  if (claim.source === "profile") return "From your seller profile";
  const fact = facts.find((f) => f.id === claim.fact_id);
  return fact ? `${fact.kind}: ${fact.value} (source: ${fact.source_url})` : "Verified Fact";
}

/** The body with each claim wrapped in a <mark>: hover shows its Fact and source, unmapped ones are flagged. */
function Highlighted({ draft }: { draft: Draft }) {
  const { body, claim_check, facts } = draft;
  const spots = claim_check.claims
    .map((c) => ({ claim: c, at: body.indexOf(c.text) }))
    .filter((s) => s.at >= 0)
    .sort((a, b) => a.at - b.at);
  const parts: ReactNode[] = [];
  let pos = 0;
  for (const { claim, at } of spots) {
    if (at < pos) continue; // overlaps the previous claim
    parts.push(body.slice(pos, at));
    parts.push(
      <mark
        key={at}
        title={claimTitle(claim, facts)}
        data-flagged={claim.mapped ? undefined : "true"}
        className={claim.mapped ? "rounded bg-emerald-100 px-0.5" : "rounded bg-amber-200 px-0.5 underline decoration-wavy"}
      >
        {claim.text}
      </mark>,
    );
    pos = at + claim.text.length;
  }
  parts.push(body.slice(pos));
  return <p className="whitespace-pre-wrap text-sm leading-relaxed">{parts}</p>;
}

/** Generate a first-email Draft for an Account and review it with its claims highlighted. */
export function DraftPanel({ companyId }: { companyId: number }) {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [role, setRole] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  useEffect(() => {
    let live = true;
    fetch(`/api/v1/accounts/${companyId}/drafts`)
      .then((r) => (r.ok ? (r.json() as Promise<Draft[]>) : []))
      .then((d) => live && setDrafts((cur) => (cur.length ? cur : d))) // never clobber a fresh draft
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [companyId]);

  async function generate() {
    setBusy(true);
    try {
      const r = await fetch(`/api/v1/accounts/${companyId}/drafts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contact_role: role.trim() }),
      });
      if (!r.ok) {
        const detail = await r.json().then((b) => (typeof b?.detail === "string" ? b.detail : null)).catch(() => null);
        toast.error(detail ?? "Could not write the draft; try again");
        return;
      }
      const draft = (await r.json()) as Draft;
      setDrafts((d) => [draft, ...d]);
      toast.success("Draft written");
    } finally {
      setBusy(false);
    }
  }

  const latest = drafts[0];
  const flagged = latest ? latest.claim_check.claims.filter((c) => !c.mapped).length : 0;

  return (
    <Card>
      <h3 className="mb-3 text-base font-bold">First email</h3>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <Field label="Contact role">
          <Input value={role} placeholder="e.g. CFO" onChange={(e) => setRole(e.target.value)} />
        </Field>
        <Button disabled={busy || !role.trim()} onClick={generate}>
          Generate first email
        </Button>
      </div>
      {latest && (
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-2">
            <Badge>{latest.contact_role}</Badge>
            <span className="text-sm font-medium">{latest.subject}</span>
          </div>
          <Highlighted draft={latest} />
          {flagged > 0 ? (
            <p className="text-sm text-amber-800">
              {flagged} {flagged === 1 ? "claim" : "claims"} could not be matched to a verified Fact (highlighted in
              amber). Check or remove before sending.
            </p>
          ) : (
            <p className="text-sm text-ink-soft">Every claim is backed by a verified Fact. Hover a highlight to see it.</p>
          )}
        </div>
      )}
    </Card>
  );
}
