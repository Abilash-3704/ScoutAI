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

// "approved" is set by approving a Draft, never chosen here.
const STATUSES = ["new", "reviewing", "contacted"] as const;

const label = (s: string) => s.replace(/_/g, " ");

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
  if (a.kind === "status_change") return `Status ${a.from_status} to ${a.to_status}`;
  if (a.kind === "dismissed") return `Dismissed (${a.detail})`;
  if (a.kind === "exclusion_added") return `Added ${a.detail} to your exclusions`;
  return "Notes updated";
}

/** The signed-in user's own Account for a Company: status, notes, dismissal and activity. */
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

  return (
    <Card>
      <div className="mb-3 flex items-center gap-2">
        <h3 className="text-base font-bold">Your account</h3>
        <Badge variant="secondary">{label(account.status)}</Badge>
        {dismissed && account.dismissal_reason && <Badge variant="secondary">{label(account.dismissal_reason)}</Badge>}
      </div>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <Field label="Status">
          <NativeSelect
            value={dismissed ? "" : account.status}
            onChange={(e) => e.target.value && send("PATCH", "", { status: e.target.value }, "Status updated")}
          >
            {dismissed && <NativeSelectOption value="">dismissed</NativeSelectOption>}
            {account.status === "approved" && (
              <NativeSelectOption value="approved" disabled>
                approved
              </NativeSelectOption>
            )}
            {STATUSES.map((s) => (
              <NativeSelectOption key={s} value={s}>
                {s}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </Field>
        {!dismissed && !dismissing && (
          <Button variant="outline" onClick={() => setDismissing(true)}>
            Dismiss
          </Button>
        )}
      </div>
      {dismissing && !dismissed && (
        <div className="mb-3 flex flex-col gap-3 rounded-field border border-line p-3">
          <Field label="Dismissal reason">
            <NativeSelect
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            >
              {DISMISSAL_REASONS.map((r) => (
                <NativeSelectOption key={r} value={r}>
                  {label(r)}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Dismissal note (optional)">
            <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <div className="flex gap-2">
            <Button
              onClick={async () => {
                await send("POST", "/dismiss", { reason, note: note.trim() || null }, "Company dismissed");
                setDismissing(false);
                setNote("");
              }}
            >
              Confirm dismissal
            </Button>
            <Button variant="ghost" onClick={() => setDismissing(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      <Field label="Notes">
        <Textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
      <Button
        variant="outline"
        className="mt-2"
        disabled={notes === account.notes}
        onClick={() => send("PATCH", "", { notes }, "Notes saved")}
      >
        Save notes
      </Button>
      <h4 className="mb-1 mt-5 text-sm font-bold">Activity</h4>
      {account.activity.length === 0 ? (
        <p className="text-sm text-ink-soft">No activity yet.</p>
      ) : (
        <ul className="text-sm text-ink-soft">
          {account.activity.map((a) => (
            <li key={a.id}>{describe(a)}</li>
          ))}
        </ul>
      )}
    </Card>
  );
}
