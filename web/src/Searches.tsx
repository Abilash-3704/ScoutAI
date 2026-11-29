import { FormEvent, useEffect, useRef, useState } from "react";

import { Alert, Badge, Button, Card, Field, Input, PageHeader, Textarea } from "./ui";

type Match = {
  id: number;
  company_id: number;
  domain: string;
  name: string | null;
  low_data: boolean;
  status: "pending" | "researching" | "done" | "failed";
  error: string | null;
};

type SearchState = {
  id: number;
  query: string;
  status: "running" | "completed" | "failed";
  error: string | null;
  matches: Match[];
};

type IcpOption = { id: number; name: string };

const STATUS_LABELS: Record<Match["status"], string> = {
  pending: "Waiting",
  researching: "Researching...",
  done: "Researched",
  failed: "Failed",
};

export function Searches() {
  const [query, setQuery] = useState("");
  const [count, setCount] = useState("20");
  const [icpId, setIcpId] = useState("");
  const [icps, setIcps] = useState<IcpOption[]>([]);
  const [search, setSearch] = useState<SearchState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const source = useRef<EventSource | null>(null);

  useEffect(() => {
    fetch("/api/v1/icps")
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: IcpOption[]) => setIcps(rows))
      .catch(() => setIcps([]));
    return () => source.current?.close();
  }, []);

  function follow(searchId: number) {
    source.current?.close();
    const es = new EventSource(`/api/v1/searches/${searchId}/events`);
    source.current = es;
    es.addEventListener("match", (e) => {
      const match = JSON.parse((e as MessageEvent).data) as Match;
      setSearch((s) => {
        if (!s) return s;
        const known = s.matches.some((m) => m.id === match.id);
        return { ...s, matches: known ? s.matches.map((m) => (m.id === match.id ? match : m)) : [...s.matches, match] };
      });
    });
    es.addEventListener("done", (e) => {
      const done = JSON.parse((e as MessageEvent).data) as { status: SearchState["status"]; error: string | null };
      setSearch((s) => (s ? { ...s, status: done.status, error: done.error } : s));
      es.close();
    });
  }

  async function start(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const payload: Record<string, unknown> = { count: Number(count) };
      if (query.trim()) payload.query = query.trim();
      if (icpId) payload.icp_id = Number(icpId);
      const r = await fetch("/api/v1/searches", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await r.json().catch(() => null);
      if (!r.ok) {
        setError(typeof body?.detail === "string" ? body.detail : "Could not start the search; check your input");
        return;
      }
      setSearch(body as SearchState);
      if ((body as SearchState).status === "running") follow((body as SearchState).id);
    } catch {
      setError("Could not reach the server; try again");
    } finally {
      setBusy(false);
    }
  }

  const failed = search?.matches.filter((m) => m.status === "failed").length ?? 0;
  const canStart = !busy && (query.trim() !== "" || icpId !== "");

  return (
    <section>
      <PageHeader title="Search" />
      <form onSubmit={start} className="mb-8 flex flex-col gap-4">
        <Field label="Who are you looking for?">
          <Textarea
            rows={3}
            value={query}
            placeholder="Series A fintechs in Germany hiring their first sales rep"
            onChange={(e) => setQuery(e.target.value)}
          />
        </Field>
        <div className="flex items-end gap-3">
          {icps.length > 0 && (
            <Field label="Or use an ICP" className="flex-1">
              <select
                className="h-10 w-full rounded-field border border-line bg-surface px-3 text-sm"
                value={icpId}
                onChange={(e) => setIcpId(e.target.value)}
              >
                <option value="">None</option>
                {icps.map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.name}
                  </option>
                ))}
              </select>
            </Field>
          )}
          <Field label="How many companies">
            <Input
              type="number"
              min={1}
              max={100}
              value={count}
              className="w-28"
              onChange={(e) => setCount(e.target.value)}
            />
          </Field>
          <Button type="submit" disabled={!canStart}>
            {busy ? "Starting..." : "Search"}
          </Button>
        </div>
      </form>
      {error && <Alert>{error}</Alert>}
      {search && (
        <div className="flex flex-col gap-4">
          <p className="text-sm text-ink-soft">
            {search.status === "running" && "Searching and researching..."}
            {search.status === "completed" &&
              `Done: ${search.matches.length - failed} researched${failed ? `, ${failed} failed` : ""}.`}
          </p>
          {search.status === "failed" && <Alert>{search.error ?? "The search failed; try again"}</Alert>}
          <ul className="flex flex-col gap-3">
            {search.matches.map((m) => (
              <li key={m.id}>
                <Card>
                  <div className="flex items-center gap-3">
                    <span className="font-medium">{m.name ?? m.domain}</span>
                    {m.name && <span className="text-sm text-ink-soft">{m.domain}</span>}
                    <Badge>{STATUS_LABELS[m.status]}</Badge>
                    {m.low_data && m.status === "done" && <Badge>low data</Badge>}
                  </div>
                  {m.error && <p className="mt-1 text-sm text-ink-soft">{m.error}</p>}
                </Card>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
