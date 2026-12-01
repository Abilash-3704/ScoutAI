import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import type { AccountRow } from "./api";
import { Field, PageHeader } from "./ui";

const STATUSES = ["new", "reviewing", "approved", "contacted", "dismissed"] as const;
const NOTE_PREVIEW = 120;

const preview = (notes: string) => (notes.length > NOTE_PREVIEW ? `${notes.slice(0, NOTE_PREVIEW)}…` : notes);

function matches(row: AccountRow, text: string) {
  const needle = text.trim().toLowerCase();
  return !needle || [row.name, row.domain, row.notes].some((v) => v.toLowerCase().includes(needle));
}

function Stat({ label, value }: { label: string; value: number | string }) {
  return (
    <Card className="gap-1 px-4 py-3">
      <span className="font-display text-3xl leading-none">{value}</span>
      <span className="text-sm text-ink-soft">{label}</span>
    </Card>
  );
}

/** Every Company the user has researched, with their Account status, saved notes, score and Signals. */
export function Dashboard({ onOpenCompany }: { onOpenCompany?: (companyId: number) => void }) {
  const [rows, setRows] = useState<AccountRow[] | null>(null);
  const [draftsWaiting, setDraftsWaiting] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => {
    let current = true;
    fetch("/api/v1/accounts")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((body: AccountRow[]) => current && setRows(body))
      .catch(() => current && toast.error("Could not load your companies", ERROR_TOAST));
    fetch("/api/v1/drafts")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((body: unknown[]) => current && setDraftsWaiting(body.length))
      .catch(() => {});
    return () => {
      current = false;
    };
  }, []);

  const shown = (rows ?? []).filter((r) => (!status || r.status === status) && matches(r, text));

  return (
    <div>
      <PageHeader title="Dashboard" />
      {rows === null ? (
        <p className="text-ink-soft">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="text-ink-soft">
          No companies researched yet. Research one in Companies, or run a Search, and it will show up here.
        </p>
      ) : (
        <>
          <section aria-label="Summary" className="mb-8 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Companies researched" value={rows.length} />
            <Stat label="Notes saved" value={rows.filter((r) => r.notes.trim()).length} />
            <Stat label="Signals found" value={rows.reduce((n, r) => n + r.signal_count, 0)} />
            {draftsWaiting !== null && <Stat label="Drafts waiting" value={draftsWaiting} />}
          </section>
          <div className="mb-4 flex flex-wrap items-end gap-3">
            <Field label="Search companies" className="min-w-56 flex-1">
              <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Name, domain or notes" />
            </Field>
            <Field label="Status">
              <NativeSelect value={status} onChange={(e) => setStatus(e.target.value)}>
                <NativeSelectOption value="">All</NativeSelectOption>
                {STATUSES.map((s) => (
                  <NativeSelectOption key={s} value={s}>
                    {s}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
          </div>
          {shown.length === 0 ? (
            <p className="text-ink-soft">No companies match.</p>
          ) : (
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-ink text-ink-soft">
                  <th className="py-2 pr-3 font-normal">Company</th>
                  <th className="py-2 pr-3 font-normal">Status</th>
                  <th className="py-2 pr-3 font-normal">Score</th>
                  <th className="py-2 pr-3 font-normal">Signals</th>
                  <th className="py-2 font-normal">Notes</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.company_id} className="border-b border-line align-top">
                    <td className="py-3 pr-3">
                      <Button
                        variant="ghost"
                        aria-label={`Open ${r.name}`}
                        className="h-auto px-0 py-0 font-medium underline"
                        onClick={() => onOpenCompany?.(r.company_id)}
                      >
                        {r.name}
                      </Button>
                      <div className="text-xs text-ink-soft">{r.domain}</div>
                      {r.low_data && <Badge variant="secondary">low data</Badge>}
                    </td>
                    <td className="py-3 pr-3">
                      <Badge variant="secondary">{r.status}</Badge>
                    </td>
                    <td className="py-3 pr-3">{r.latest_match ? r.latest_match.score : "–"}</td>
                    <td className="py-3 pr-3">
                      {r.signal_count > 0 && r.hottest_signal ? (
                        <>
                          <span>{r.signal_count}</span>
                          <div className="text-xs text-ink-soft">{r.hottest_signal.summary}</div>
                        </>
                      ) : (
                        "–"
                      )}
                    </td>
                    <td className="py-3 text-ink-soft">{preview(r.notes) || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}
