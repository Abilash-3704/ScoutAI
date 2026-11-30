import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { useState } from "react";

import type { Draft } from "./DraftPanel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Field } from "./ui";

const json = (payload?: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: payload === undefined ? undefined : JSON.stringify(payload),
});

async function errorDetail(r: Response) {
  return r.json().then((b) => (typeof b?.detail === "string" ? b.detail : null)).catch(() => null);
}

/** What the user pastes into their mail client. */
export const emailText = (d: Draft) => (d.copy_only ? d.body : `Subject: ${d.subject}\n\n${d.body}`);

/**
 * Approve or reject one Draft version, then copy it and mark the Account contacted once approved.
 * Nothing here ever marks an Account contacted by itself: the user presses the button.
 */
export function DraftActions({
  draft,
  onChange,
  onContacted,
}: {
  draft: Draft;
  onChange: (d: Draft) => void;
  onContacted?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const status = draft.status ?? "pending";
  const base = `/api/v1/accounts/${draft.company_id}`;

  async function run<T>(url: string, payload: unknown, fallback: string, done: (j: T) => void) {
    setBusy(true);
    try {
      const r = await fetch(url, json(payload));
      if (!r.ok) {
        toast.error((await errorDetail(r)) ?? fallback, ERROR_TOAST);
        return;
      }
      done((await r.json()) as T);
    } catch {
      toast.error("Could not reach the server; try again", ERROR_TOAST);
    } finally {
      setBusy(false);
    }
  }

  const approve = () =>
    run<Draft>(`${base}/drafts/${draft.id}/approve`, { version: draft.version }, "Could not approve; try again", (d) => {
      onChange({ ...draft, ...d });
      toast.success("Approved: the company is now approved and the other variants are closed");
    });
  const reject = () =>
    run<Draft>(
      `${base}/drafts/${draft.id}/reject`,
      { version: draft.version, reason: reason.trim() },
      "Could not reject; try again",
      (d) => {
        onChange({ ...draft, ...d });
        setRejecting(false);
        setReason("");
        toast.success("Draft rejected");
      },
    );
  const contacted = () =>
    run<{ status: string }>(`${base}/contacted`, undefined, "Could not update the company; try again", () => {
      onContacted?.();
      toast.success("Marked as contacted");
    });
  async function copy() {
    try {
      await navigator.clipboard.writeText(emailText(draft));
      toast.success("Copied to the clipboard");
    } catch {
      toast.error("Could not copy; select the text and copy it by hand", ERROR_TOAST);
    }
  }

  if (status === "closed") return <p className="text-sm text-ink-soft">Closed: another variant was approved.</p>;
  if (status === "rejected")
    return <p className="text-sm text-ink-soft">Rejected{draft.reject_reason ? `: ${draft.reject_reason}` : ""}</p>;
  if (status === "approved")
    return (
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">Approved (version {draft.approved_version ?? draft.version})</span>
        <Button variant="outline" onClick={copy}>
          Copy to clipboard
        </Button>
        {draft.account_status === "contacted" ? (
          <span className="text-sm text-ink-soft">Contacted</span>
        ) : (
          <Button variant="outline" disabled={busy} onClick={contacted}>
            Mark contacted
          </Button>
        )}
      </div>
    );
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={busy} onClick={approve}>
          Approve
        </Button>
        <Button variant="outline" disabled={busy} onClick={() => setRejecting((r) => !r)}>
          Reject
        </Button>
      </div>
      {rejecting && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Reason for rejecting" className="flex-1">
            <Input value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <Button disabled={busy || !reason.trim()} onClick={reject}>
            Confirm reject
          </Button>
        </div>
      )}
    </div>
  );
}
