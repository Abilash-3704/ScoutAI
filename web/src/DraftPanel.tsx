import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { DraftActions } from "./DraftActions";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Field } from "./ui";

type Claim = { text: string; source: string; fact_id: number | null; mapped: boolean };
type DraftFact = { id: number; kind: string; value: string; source_url: string; evidence: string };
export type Draft = {
  company_id?: number;
  status?: "pending" | "approved" | "rejected" | "closed";
  approved_version?: number | null;
  reject_reason?: string | null;
  company_name?: string;
  account_status?: string;
  id: number;
  kind?: string;
  copy_only?: boolean;
  sequence_id?: number | null;
  step_day?: number | null;
  contact_role: string;
  version: number;
  tone: string | null;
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
export function Highlighted({ draft }: { draft: Draft }) {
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

const TONES = ["friendly", "formal", "short", "direct"];
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);
const base = (companyId: number, id?: number) =>
  `/api/v1/accounts/${companyId}/drafts${id === undefined ? "" : `/${id}`}`;

async function errorDetail(r: Response) {
  return r.json().then((b) => (typeof b?.detail === "string" ? b.detail : null)).catch(() => null);
}

const post = (payload?: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: payload === undefined ? undefined : JSON.stringify(payload),
});

/** One Draft at its current version: highlighted claims, inline edit, tones, history, subject ideas. */
export function DraftCard({
  companyId,
  draft,
  onChange,
  onVariants,
}: {
  companyId: number;
  draft: Draft;
  onChange: (d: Draft) => void;
  onVariants: (d: Draft[]) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const [ideas, setIdeas] = useState<string[]>([]);
  const [history, setHistory] = useState<Draft[] | null>(null);

  /** Call the API; on success run `done` with the JSON, on failure toast the server's reason. */
  async function call<T>(path: string, init: RequestInit | undefined, fallback: string, done: (j: T) => void) {
    setBusy(true);
    try {
      const r = await fetch(`${base(companyId, draft.id)}${path}`, init);
      if (!r.ok) {
        toast.error((await errorDetail(r)) ?? fallback, ERROR_TOAST);
        return;
      }
      done((await r.json()) as T);
    } finally {
      setBusy(false);
    }
  }
  const saved = (d: Draft) => {
    onChange(d);
    setSubject(d.subject);
    setBody(d.body);
    setEditing(false);
    setIdeas([]);
    setHistory((h) => (h ? [d, ...h.filter((v) => v.version !== d.version)] : h));
  };
  const retone = (tone?: string) =>
    call<Draft>(
      "/regenerate",
      post(tone ? { tone } : {}),
      "Could not regenerate; try again",
      (d) => {
        saved(d);
        toast.success(tone ? `Rewritten in a ${tone} tone` : "Regenerated as a new version");
      },
    );
  const save = () =>
    call<Draft>(
      "",
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ subject: subject.trim(), body: body.trim() }),
      },
      "Could not save the edit; try again",
      (d) => {
        saved(d);
        toast.success("Saved as a new version");
      },
    );

  const flagged = draft.claim_check.claims.filter((c) => !c.mapped).length;
  const copyOnly = draft.copy_only === true;
  const approved = draft.status === "approved"; // final: the approved text must not drift
  const changed = subject.trim() !== draft.subject || body.trim() !== draft.body;

  return (
    <div className="flex flex-col gap-2 rounded-md border border-line p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="secondary">{draft.contact_role}</Badge>
        <Badge variant="secondary">Version {draft.version}</Badge>
        {draft.tone && <Badge variant="secondary">{cap(draft.tone)} tone</Badge>}
        {draft.step_day != null && <Badge variant="secondary">Day {draft.step_day}</Badge>}
        {copyOnly && <Badge variant="secondary">Copy only</Badge>}
      </div>
      {editing ? (
        <div className="flex flex-col gap-2">
          {!copyOnly && (
            <Field label="Subject">
              <Input value={subject} onChange={(e) => setSubject(e.target.value)} />
            </Field>
          )}
          <Field label="Body">
            <Textarea rows={8} value={body} onChange={(e) => setBody(e.target.value)} />
          </Field>
          <div className="flex gap-2">
            <Button disabled={busy || (!copyOnly && !subject.trim()) || !body.trim() || !changed} onClick={save}>
              Save new version
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                setEditing(false);
                setSubject(draft.subject);
                setBody(draft.body);
              }}
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <>
          {!copyOnly && <span className="text-sm font-medium">{draft.subject}</span>}
          <Highlighted draft={draft} />
          {flagged > 0 ? (
            <p className="text-sm text-amber-800">
              {flagged} {flagged === 1 ? "claim" : "claims"} could not be matched to a verified Fact (highlighted in
              amber). Check or remove before sending.
            </p>
          ) : (
            <p className="text-sm text-ink-soft">Every claim is backed by a verified Fact. Hover a highlight to see it.</p>
          )}
        </>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {!editing && !approved && (
          <Button variant="outline" onClick={() => setEditing(true)}>
            Edit
          </Button>
        )}
        {!approved && (
          <Button variant="outline" disabled={busy} onClick={() => retone()}>
            Regenerate
          </Button>
        )}
        {!approved &&
          TONES.map((t) => (
            <Button key={t} variant="ghost" disabled={busy} onClick={() => retone(t)}>
              {cap(t)}
            </Button>
          ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          disabled={busy}
          onClick={() =>
            call<Draft[]>("/variants", post({ count: 2 }), "Could not write variants; try again", (ds) => {
              onVariants(ds);
              toast.success("Variants written");
            })
          }
        >
          Generate variants
        </Button>
        {!copyOnly && (
          <Button
            variant="outline"
            disabled={busy}
            onClick={() =>
              call<{ subjects: string[] }>("/subjects", post(), "Could not suggest subjects; try again", (j) =>
                setIdeas(j.subjects),
              )
            }
          >
            Suggest subjects
          </Button>
        )}
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() =>
            history
              ? setHistory(null)
              : call<Draft[]>("/versions", undefined, "Could not load the history; try again", setHistory)
          }
        >
          Version history
        </Button>
      </div>
      {ideas.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {ideas.map((s) => (
            <Button
              key={s}
              variant="outline"
              onClick={() => {
                setSubject(s);
                setBody(draft.body);
                setEditing(true);
              }}
            >
              {s}
            </Button>
          ))}
        </div>
      )}
      <DraftActions draft={draft} onChange={onChange} onContacted={() => onChange({ ...draft, account_status: "contacted" })} />
      {history && (
        <ol aria-label="Versions" className="flex flex-col gap-2 border-t border-line pt-2">
          {history.map((v) => (
            <li key={v.version} className="text-sm">
              <span className="font-medium">Version {v.version}</span> <span className="text-ink-soft">{v.subject}</span>
              <p className="whitespace-pre-wrap text-ink-soft">{v.body}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

type Sequence = { id: number; company_id: number; contact_role: string; drafts: Draft[] };

/** A Sequence: its steps in day order, approved together at the versions shown. */
function SequenceCard({
  companyId,
  sequence,
  onChange,
  onVariants,
}: {
  companyId: number;
  sequence: Sequence;
  onChange: (id: number, draft: Draft) => void;
  onVariants: (d: Draft[]) => void;
}) {
  const [busy, setBusy] = useState(false);
  const pending = sequence.drafts.every((d) => (d.status ?? "pending") === "pending");

  async function approve() {
    setBusy(true);
    try {
      const versions = Object.fromEntries(sequence.drafts.map((d) => [String(d.id), d.version]));
      const r = await fetch(`/api/v1/accounts/${companyId}/sequences/${sequence.id}/approve`, post({ versions }));
      if (!r.ok) {
        toast.error((await errorDetail(r)) ?? "Could not approve the sequence; try again", ERROR_TOAST);
        return;
      }
      const done = (await r.json()) as Sequence;
      done.drafts.forEach((d) => onChange(sequence.id, { ...sequence.drafts.find((x) => x.id === d.id), ...d }));
      toast.success("Sequence approved: every step is approved at the version shown");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-md border border-line p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-bold">Sequence for {sequence.contact_role}</h4>
        {pending && (
          <Button disabled={busy} onClick={approve}>
            Approve sequence
          </Button>
        )}
      </div>
      {sequence.drafts.map((d) => (
        <DraftCard
          key={d.id}
          companyId={companyId}
          draft={d}
          onChange={(n) => onChange(sequence.id, n)}
          onVariants={onVariants}
        />
      ))}
    </div>
  );
}

/** Generate first emails, Sequences and LinkedIn notes for an Account, then edit, retone and approve them. */
export function DraftPanel({ companyId }: { companyId: number }) {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [sequences, setSequences] = useState<Sequence[]>([]);
  const [role, setRole] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    setDrafts([]); // never show another company's drafts while this one loads
    setSequences([]);
    fetch(base(companyId))
      .then((r) => (r.ok ? (r.json() as Promise<Draft[]>) : []))
      // `cur` only holds drafts made since this company loaded, so keep those over the fetched ones
      .then((d) => live && setDrafts((cur) => [...cur, ...d.filter((x) => x.sequence_id == null && !cur.some((c) => c.id === x.id))]))
      .catch(() => {});
    fetch(`/api/v1/accounts/${companyId}/sequences`)
      .then((r) => (r.ok ? (r.json() as Promise<Sequence[]>) : []))
      .then((s) => live && setSequences((cur) => [...cur, ...s.filter((x) => Array.isArray(x.drafts) && !cur.some((c) => c.id === x.id))]))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [companyId]);

  /** POST to a generator; `done` gets the JSON on success, otherwise the server's reason is toasted. */
  async function generate<T>(path: string, fallback: string, done: (j: T) => void) {
    setBusy(true);
    try {
      const r = await fetch(`/api/v1/accounts/${companyId}/${path}`, post({ contact_role: role.trim() }));
      if (!r.ok) {
        toast.error((await errorDetail(r)) ?? fallback, ERROR_TOAST);
        return;
      }
      done((await r.json()) as T);
    } finally {
      setBusy(false);
    }
  }

  const changeDraft = (n: Draft) => setDrafts((all) => all.map((x) => (x.id === n.id ? n : x)));
  const changeStep = (sequenceId: number, n: Draft) =>
    setSequences((all) =>
      all.map((s) => (s.id === sequenceId ? { ...s, drafts: s.drafts.map((x) => (x.id === n.id ? n : x)) } : s)),
    );
  const addVariants = (vs: Draft[]) => setDrafts((all) => [...vs, ...all]);

  return (
    <Card>
      <h3 className="mb-3 text-base font-bold">Outreach</h3>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <Field label="Contact role">
          <Input value={role} placeholder="e.g. CFO" onChange={(e) => setRole(e.target.value)} />
        </Field>
        <Button
          disabled={busy || !role.trim()}
          onClick={() =>
            generate<Draft>("drafts", "Could not write the draft; try again", (d) => {
              setDrafts((all) => [d, ...all]);
              toast.success("Draft written");
            })
          }
        >
          Generate first email
        </Button>
        <Button
          variant="outline"
          disabled={busy || !role.trim()}
          onClick={() =>
            generate<Sequence>("sequences", "Could not write the sequence; try again", (s) => {
              setSequences((all) => [s, ...all]);
              toast.success("Sequence written");
            })
          }
        >
          Generate sequence
        </Button>
        <Button
          variant="outline"
          disabled={busy || !role.trim()}
          onClick={() =>
            generate<Draft>("linkedin-notes", "Could not write the note; try again", (d) => {
              setDrafts((all) => [d, ...all]);
              toast.success("LinkedIn note written");
            })
          }
        >
          Generate LinkedIn note
        </Button>
      </div>
      <div className="flex flex-col gap-3">
        {sequences.map((s) => (
          <SequenceCard key={s.id} companyId={companyId} sequence={s} onChange={changeStep} onVariants={addVariants} />
        ))}
        {drafts.map((d) => (
          <DraftCard key={d.id} companyId={companyId} draft={d} onChange={changeDraft} onVariants={addVariants} />
        ))}
      </div>
    </Card>
  );
}
