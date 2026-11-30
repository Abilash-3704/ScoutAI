import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { useEffect, useState } from "react";

import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { Field } from "./ui";

export const DISMISSAL_REASONS = [
  "too_small",
  "too_large",
  "wrong_industry",
  "wrong_location",
  "competitor",
  "existing_customer",
  "bad_timing",
  "other",
] as const;

// The path an Account normally follows. "approved" is set by approving a Draft, never chosen here.
const STEPS = [
  { status: "new", title: "New", hint: "Read the research, then mark it as reviewing." },
  { status: "reviewing", title: "Reviewing", hint: "Write a draft email and approve it when it is ready." },
  { status: "approved", title: "Approved", hint: "Once you have actually reached out, mark it as contacted." },
  { status: "contacted", title: "Contacted", hint: "Done. This company is left out of future searches." },
] as const;

const REASON_LABELS: Record<string, string> = {
  too_small: "Too small",
  too_large: "Too large",
  wrong_industry: "Wrong industry",
  wrong_location: "Wrong location",
  competitor: "A competitor",
  existing_customer: "Already a customer",
  bad_timing: "Bad timing",
  other: "Other",
};

const label = (s: string) => s.replace(/_/g, " ");
const when = (iso: string) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";

type Activity = {
  id: number;
  kind: string;
  from_status: string | null;
  to_status: string | null;
  detail: string | null;
  created_at: string;
};

type Account = {
  company_id: number;
  status: string;
  notes: string;
  dismissal_reason: string | null;
  dismissal_note: string | null;
  activity: Activity[];
};

function describe(a: Activity) {
  if (a.kind === "status_change") return `Moved from ${a.from_status} to ${a.to_status}`;
  if (a.kind === "dismissed") return `Dismissed (${label(a.detail ?? "")})`;
  if (a.kind === "exclusion_added") return `Added ${a.detail} to your exclusions`;
  return "Notes updated";
}

/** Where the user is with one Company: a progress tracker, a "not a fit" exit, private notes and history. */
export function AccountPanel({ companyId }: { companyId: number }) {
  const [account, setAccount] = useState<Account | null>(null);
  const [notes, setNotes] = useState("");
  const [reason, setReason] = useState<string>("too_small");
  const [note, setNote] = useState("");
  const [dismissing, setDismissing] = useState(false);

  function load(a: Account) {
    setAccount(a);
    setNotes(a.notes);
  }

  useEffect(() => {
    let live = true;
    fetch(`/api/v1/accounts/${companyId}`)
      .then((r) => (r.ok ? (r.json() as Promise<Account>) : null))
      .then((a) => live && a && load(a))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [companyId]);

  async function send(method: string, path: string, body: unknown, success: string) {
    const r = await fetch(`/api/v1/accounts/${companyId}${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!r.ok) {
      toast.error("Could not save; try again", ERROR_TOAST);
      return false;
    }
    load((await r.json()) as Account);
    toast.success(success);
    return true;
  }

  if (!account) return null;
  const dismissed = account.status === "dismissed";
  const current = STEPS.findIndex((s) => s.status === account.status);
  const notesSaved = notes === account.notes;

  return (
    <Card>
      <div className="mb-1 flex items-center gap-2">
        <h3 className="text-base font-bold">Your progress</h3>
        <Badge variant="secondary">{label(account.status)}</Badge>
      </div>
      <p className="mb-4 text-sm text-ink-soft">Only you can see this. It tracks where you are with this company.</p>

      {dismissed ? (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-field border border-line bg-warm p-3">
          <div className="text-sm">
            <p className="font-bold">You dismissed this company</p>
            <p className="text-ink-soft">
              {account.dismissal_reason ? REASON_LABELS[account.dismissal_reason] ?? label(account.dismissal_reason) : "No reason given"}
              {account.dismissal_note ? `: ${account.dismissal_note}` : ""}. It will not appear in future searches.
            </p>
          </div>
          <Button variant="outline" onClick={() => send("PATCH", "", { status: "new" }, "Company restored")}>
            Restore
          </Button>
        </div>
      ) : (
        <>
          <ol className="mb-2 grid grid-cols-4 gap-2">
            {STEPS.map((step, i) => {
              const done = i < current;
              const active = i === current;
              const locked = step.status === "approved";
              return (
                <li key={step.status}>
                  <button
                    type="button"
                    aria-pressed={active}
                    aria-label={step.title}
                    disabled={active || locked}
                    title={locked ? "Set automatically when you approve a draft" : undefined}
                    onClick={() => send("PATCH", "", { status: step.status }, "Status updated")}
                    className={
                      "w-full rounded-field border px-2 py-2 text-sm transition-colors " +
                      (active
                        ? "border-ink bg-ink font-bold text-white"
                        : done
                          ? "border-line bg-warm text-ink"
                          : "border-line bg-surface text-ink-soft") +
                      (!active && !locked ? " hover:border-ink" : "")
                    }
                  >
                    {done ? "✓ " : ""}
                    {step.title}
                  </button>
                </li>
              );
            })}
          </ol>
          <p className="mb-3 text-sm text-ink-soft">{STEPS[current]?.hint}</p>
          {!dismissing && (
            <Button variant="outline" onClick={() => setDismissing(true)}>
              Not a fit
            </Button>
          )}
        </>
      )}

      {dismissing && !dismissed && (
        <div className="flex flex-col gap-3 rounded-field border border-line p-3">
          <Field label="Why is it not a fit?">
            <NativeSelect value={reason} onChange={(e) => setReason(e.target.value)}>
              {DISMISSAL_REASONS.map((r) => (
                <NativeSelectOption key={r} value={r}>
                  {REASON_LABELS[r]}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Note (optional)">
            <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <p className="text-sm text-ink-soft">
            Dismissed companies stop appearing in your searches, and your reasons help rank future results.
            {reason === "competitor" || reason === "existing_customer"
              ? " This reason also adds the company's domain to your exclusion list."
              : ""}
          </p>
          <div className="flex gap-2">
            <Button
              onClick={async () => {
                await send("POST", "/dismiss", { reason, note: note.trim() || null }, "Company dismissed");
                setDismissing(false);
                setNote("");
              }}
            >
              Dismiss company
            </Button>
            <Button variant="ghost" onClick={() => setDismissing(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}

      <div className="mt-5">
        <Field label="Your notes">
          <Textarea
            rows={3}
            placeholder="Anything worth remembering, e.g. who you spoke to or why it looks promising"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </Field>
        <div className="mt-2 flex items-center gap-3">
          <Button variant="outline" disabled={notesSaved} onClick={() => send("PATCH", "", { notes }, "Notes saved")}>
            Save notes
          </Button>
          <span className="text-sm text-ink-soft">{notesSaved ? (notes ? "Saved" : "") : "Unsaved changes"}</span>
        </div>
      </div>

      <h4 className="mb-1 mt-5 text-sm font-bold">History</h4>
      {account.activity.length === 0 ? (
        <p className="text-sm text-ink-soft">Nothing yet. Changes you make here are listed with their date.</p>
      ) : (
        <ul className="text-sm text-ink-soft">
          {account.activity.map((a) => (
            <li key={a.id}>
              {a.created_at && <span className="mr-2 text-ink-faint">{when(a.created_at)}</span>}
              {describe(a)}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
