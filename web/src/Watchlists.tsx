import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { FormEvent, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { Watchlist } from "./api";
import { Field, PageHeader } from "./ui";

const JSON_HEADERS = { "Content-Type": "application/json" };

async function failure(r: Response, fallback: string) {
  const body = await r.json().catch(() => null);
  toast.error(typeof body?.detail === "string" ? body.detail : fallback, ERROR_TOAST);
}

/** Watchlists: Companies Scout re-researches every week, with a digest email of new Signals. */
export function Watchlists({ onOpenCompany }: { onOpenCompany?: (companyId: number) => void }) {
  const [lists, setLists] = useState<Watchlist[]>([]);
  const [newName, setNewName] = useState("");
  const [domains, setDomains] = useState<Record<number, string>>({});
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  async function load() {
    try {
      const r = await fetch("/api/v1/watchlists");
      if (r.ok) setLists(await r.json());
      else await failure(r, "Could not load your watchlists");
    } catch {
      toast.error("Could not load your watchlists", ERROR_TOAST);
    }
  }

  useEffect(() => {
    load();
  }, []);

  const patch = (id: number, change: (w: Watchlist) => Watchlist) =>
    setLists((cur) => cur.map((w) => (w.id === id ? change(w) : w)));

  async function create(e: FormEvent) {
    e.preventDefault();
    const r = await fetch("/api/v1/watchlists", { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ name: newName }) });
    if (!r.ok) return failure(r, "Could not create that watchlist");
    const created: Watchlist = await r.json();
    setLists((cur) => [...cur, created]);
    setNewName("");
    toast.success(`Created ${created.name}`);
  }

  async function rename(e: FormEvent) {
    e.preventDefault();
    if (!renaming) return;
    const r = await fetch(`/api/v1/watchlists/${renaming.id}`, {
      method: "PATCH",
      headers: JSON_HEADERS,
      body: JSON.stringify({ name: renaming.name }),
    });
    if (!r.ok) return failure(r, "Could not rename that watchlist");
    const updated: Watchlist = await r.json();
    patch(renaming.id, (w) => ({ ...w, name: updated.name }));
    setRenaming(null);
    toast.success(`Renamed to ${updated.name}`);
  }

  async function remove(w: Watchlist) {
    const r = await fetch(`/api/v1/watchlists/${w.id}`, { method: "DELETE" });
    if (!r.ok) return failure(r, "Could not delete that watchlist");
    setLists((cur) => cur.filter((x) => x.id !== w.id));
    toast.success(`Deleted ${w.name}`);
  }

  async function addCompany(e: FormEvent, w: Watchlist) {
    e.preventDefault();
    const r = await fetch(`/api/v1/watchlists/${w.id}/items`, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ domain: domains[w.id] ?? "" }),
    });
    if (!r.ok) return failure(r, "Could not add that company");
    // The list payload carries the company's name and domain, so reload it.
    setDomains((d) => ({ ...d, [w.id]: "" }));
    await load();
    toast.success(r.status === 201 ? `Added to ${w.name}` : "Already on this watchlist");
  }

  async function removeCompany(w: Watchlist, companyId: number, domain: string) {
    const r = await fetch(`/api/v1/watchlists/${w.id}/items/${companyId}`, { method: "DELETE" });
    if (!r.ok) return failure(r, "Could not remove that company");
    patch(w.id, (x) => ({ ...x, items: x.items.filter((i) => i.company_id !== companyId) }));
    toast.success(`Removed ${domain}`);
  }

  async function refreshNow() {
    setRefreshing(true);
    try {
      const r = await fetch("/api/v1/watchlists/refresh", { method: "POST" });
      if (r.ok) toast.success("Refreshing your watchlists. A digest is emailed if anything new turns up.");
      else await failure(r, "Could not start the refresh");
    } catch {
      toast.error("Could not reach the server; try again", ERROR_TOAST);
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <section>
      <PageHeader title="Watchlists">
        <Button variant="outline" onClick={refreshNow} disabled={refreshing}>
          Refresh now
        </Button>
      </PageHeader>
      <p className="mb-6 text-sm text-ink-soft">
        Scout re-researches these companies every week and emails you a digest of new signals only: signals you
        have already seen never alert again.
      </p>
      <form onSubmit={create} className="mb-8 flex items-end gap-3">
        <Field label="New watchlist name" className="flex-1">
          <Input value={newName} placeholder="Priority accounts" onChange={(e) => setNewName(e.target.value)} />
        </Field>
        <Button type="submit" disabled={!newName.trim()}>
          Create watchlist
        </Button>
      </form>
      {lists.length === 0 && <p className="text-sm text-ink-soft">No watchlists yet.</p>}
      <div className="flex flex-col gap-6">
        {lists.map((w) => (
          <Card key={w.id}>
            <div className="mb-2 flex items-center justify-between gap-3">
              {renaming?.id === w.id ? (
                <form onSubmit={rename} className="flex flex-1 items-end gap-2">
                  <Field label={`Rename ${w.name}`} className="flex-1">
                    <Input value={renaming.name} onChange={(e) => setRenaming({ id: w.id, name: e.target.value })} />
                  </Field>
                  <Button type="submit" disabled={!renaming.name.trim()}>
                    Save name
                  </Button>
                  <Button type="button" variant="ghost" onClick={() => setRenaming(null)}>
                    Cancel
                  </Button>
                </form>
              ) : (
                <>
                  <h3 className="text-base font-bold">{w.name}</h3>
                  <div className="flex gap-1">
                    <Button variant="ghost" className="h-8" onClick={() => setRenaming({ id: w.id, name: w.name })}>
                      Rename {w.name}
                    </Button>
                    <Button variant="ghost" className="h-8" onClick={() => remove(w)}>
                      Delete {w.name}
                    </Button>
                  </div>
                </>
              )}
            </div>
            {w.items.length === 0 ? (
              <p className="mb-3 text-sm text-ink-soft">No companies on this watchlist.</p>
            ) : (
              <ul className="mb-3 text-sm">
                {w.items.map((i) => (
                  <li key={i.company_id} className="flex items-center justify-between py-1">
                    <span>
                      {onOpenCompany ? (
                        <button type="button" className="underline" onClick={() => onOpenCompany(i.company_id)}>
                          {i.name ?? i.domain}
                        </button>
                      ) : (
                        (i.name ?? i.domain)
                      )}
                      <span className="ml-2 text-ink-soft">{i.domain}</span>
                    </span>
                    <Button variant="ghost" className="h-8" onClick={() => removeCompany(w, i.company_id, i.domain)}>
                      Remove {i.domain}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            <form onSubmit={(e) => addCompany(e, w)} className="flex items-end gap-3">
              <Field label={`Add a company to ${w.name}`} className="flex-1">
                <Input
                  value={domains[w.id] ?? ""}
                  placeholder="acme.com (research it first on the Companies page)"
                  onChange={(e) => setDomains((d) => ({ ...d, [w.id]: e.target.value }))}
                />
              </Field>
              <Button type="submit" disabled={!(domains[w.id] ?? "").trim()}>
                Add company
              </Button>
            </form>
          </Card>
        ))}
      </div>
    </section>
  );
}
