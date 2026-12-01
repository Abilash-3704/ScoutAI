import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { useEffect, useState } from "react";

import { DraftActions } from "./DraftActions";
import { Highlighted } from "./DraftPanel";
import type { Draft } from "./DraftPanel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { stagger } from "./motion";
import { ListSkeleton, PageHeader } from "./ui";

const FILTERS = [
  { value: "pending", label: "Pending" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "closed", label: "Closed" },
];

/** The Drafts queue: every Draft awaiting a decision, with approve, reject, copy and mark contacted. */
export function Drafts() {
  const [status, setStatus] = useState("pending");
  const [drafts, setDrafts] = useState<Draft[] | null>(null);

  useEffect(() => {
    let live = true;
    setDrafts(null);
    fetch(`/api/v1/drafts?status=${status}`)
      .then((r) => (r.ok ? (r.json() as Promise<Draft[]>) : Promise.reject(new Error(String(r.status)))))
      .then((d) => live && setDrafts(d))
      .catch(() => live && (setDrafts([]), toast.error("Could not load the drafts; try again", ERROR_TOAST)));
    return () => {
      live = false;
    };
  }, [status]);

  const [bulkBusy, setBulkBusy] = useState(false);
  const confident = (drafts ?? []).filter(
    (d) => (d.status ?? "pending") === "pending" && d.claim_check.status === "passed",
  );

  async function bulkApprove() {
    setBulkBusy(true);
    try {
      const r = await fetch("/api/v1/drafts/bulk-approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: confident.map((d) => ({ company_id: d.company_id, draft_id: d.id, version: d.version })),
        }),
      });
      if (!r.ok) {
        toast.error("Could not approve the drafts; try again", ERROR_TOAST);
        return;
      }
      const out = (await r.json()) as { approved: (Draft & { draft_id: number })[]; skipped: { reason: string }[] };
      const done = new Map(out.approved.map((d) => [d.draft_id, d]));
      setDrafts((all) => all && all.map((x) => (done.has(x.id) ? { ...x, ...done.get(x.id)! } : x)));
      toast.success(`Approved ${out.approved.length} ${out.approved.length === 1 ? "draft" : "drafts"}`);
      if (out.skipped.length) toast.error(`${out.skipped.length} skipped: ${out.skipped[0].reason}`, ERROR_TOAST);
    } catch {
      toast.error("Could not reach the server; try again", ERROR_TOAST);
    } finally {
      setBulkBusy(false);
    }
  }

  const replace = (n: Draft) => setDrafts((all) => all && all.map((x) => (x.id === n.id ? n : x)));
  const contacted = (companyId?: number) =>
    setDrafts((all) => all && all.map((x) => (x.company_id === companyId ? { ...x, account_status: "contacted" } : x)));

  return (
    <section>
      <PageHeader title="Drafts" />
      <div role="group" aria-label="Show" className="mb-4 flex gap-2">
        {FILTERS.map((f) => (
          <Button
            key={f.value}
            variant={status === f.value ? "default" : "outline"}
            aria-pressed={status === f.value}
            onClick={() => setStatus(f.value)}
            className="h-auto px-3.5 py-1.5"
          >
            {f.label}
          </Button>
        ))}
      </div>
      {status === "pending" && confident.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <Button disabled={bulkBusy} onClick={bulkApprove}>
            Approve {confident.length} high-confidence {confident.length === 1 ? "draft" : "drafts"}
          </Button>
          <span className="text-sm text-ink-soft">Only drafts whose claims are all backed by verified Facts.</span>
        </div>
      )}
      {drafts === null ? (
        <ListSkeleton rows={3} />
      ) : drafts.length === 0 ? (
        <p className="text-sm text-ink-soft">No {status} drafts.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {drafts.map((d, i) => (
            <li key={d.id} className="rise" style={stagger(i)}>
              <Card className="flex flex-col gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{d.company_name}</span>
                  <Badge variant="secondary">{d.contact_role}</Badge>
                  <Badge variant="secondary">Version {d.version}</Badge>
                  {d.step_day != null && <Badge variant="secondary">Day {d.step_day}</Badge>}
                  {d.copy_only && <Badge variant="secondary">Copy only</Badge>}
                </div>
                {!d.copy_only && <span className="text-sm font-medium">{d.subject}</span>}
                <Highlighted draft={d} />
                {d.claim_check.claims.some((c) => !c.mapped) && (
                  <p className="text-sm text-amber-800">
                    Some claims could not be matched to a verified Fact (highlighted in amber).
                  </p>
                )}
                <DraftActions draft={d} onChange={replace} onContacted={() => contacted(d.company_id)} />
              </Card>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
