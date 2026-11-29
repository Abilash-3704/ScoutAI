import { useEffect, useState } from "react";

import { DraftActions } from "./DraftActions";
import { Highlighted } from "./DraftPanel";
import type { Draft } from "./DraftPanel";
import { useToast } from "./Toast";
import { Badge, Card, PageHeader } from "./ui";

const FILTERS = [
  { value: "pending", label: "Pending" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "closed", label: "Closed" },
];

/** The Drafts queue: every Draft awaiting a decision, with approve, reject, copy and mark contacted. */
export function Drafts() {
  const toast = useToast();
  const [status, setStatus] = useState("pending");
  const [drafts, setDrafts] = useState<Draft[] | null>(null);

  useEffect(() => {
    let live = true;
    setDrafts(null);
    fetch(`/api/v1/drafts?status=${status}`)
      .then((r) => (r.ok ? (r.json() as Promise<Draft[]>) : Promise.reject(new Error(String(r.status)))))
      .then((d) => live && setDrafts(d))
      .catch(() => live && (setDrafts([]), toast.error("Could not load the drafts; try again")));
    return () => {
      live = false;
    };
  }, [status, toast]);

  const replace = (n: Draft) => setDrafts((all) => all && all.map((x) => (x.id === n.id ? n : x)));
  const contacted = (companyId?: number) =>
    setDrafts((all) => all && all.map((x) => (x.company_id === companyId ? { ...x, account_status: "contacted" } : x)));

  return (
    <section>
      <PageHeader title="Drafts" />
      <div role="group" aria-label="Show" className="mb-4 flex gap-2">
        {FILTERS.map((f) => (
          <button
            key={f.value}
            type="button"
            aria-pressed={status === f.value}
            onClick={() => setStatus(f.value)}
            className={`cursor-pointer rounded-full border px-3.5 py-1.5 text-sm ${
              status === f.value ? "border-ink bg-ink text-white" : "border-line bg-surface hover:border-ink"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>
      {drafts === null ? (
        <p className="text-sm text-ink-soft">Loading...</p>
      ) : drafts.length === 0 ? (
        <p className="text-sm text-ink-soft">No {status} drafts.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {drafts.map((d) => (
            <li key={d.id}>
              <Card className="flex flex-col gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{d.company_name}</span>
                  <Badge>{d.contact_role}</Badge>
                  <Badge>Version {d.version}</Badge>
                </div>
                <span className="text-sm font-medium">{d.subject}</span>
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
