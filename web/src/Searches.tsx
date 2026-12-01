import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { FormEvent, useEffect, useRef, useState } from "react";

import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { stagger } from "./motion";
import { Collapse, Field, PageHeader, ScoreBar } from "./ui";

type Match = {
  id: number;
  company_id: number;
  domain: string;
  name: string | null;
  low_data: boolean;
  status: "pending" | "researching" | "done" | "failed";
  error: string | null;
  fit_score: number | null;
  timing_score: number | null;
  score: number | null;
  explanation: string | null;
};

type SearchState = {
  id: number;
  query: string;
  status: "running" | "completed" | "failed";
  error: string | null;
  filters?: ParsedFilters | null;
  matches: Match[];
};

type ParsedFilters = {
  location: string[];
  industry: string[];
  size: string | null;
  stage: string[];
  tech: string[];
  signals: string[];
};

// "Location: Bangalore · Size: 5-50 · Wants: hiring"; empty when Scout understood nothing.
function filtersSummary(f: ParsedFilters | null | undefined) {
  if (!f) return "";
  const parts: [string, string][] = [
    ["Location", f.location.join(", ")],
    ["Industry", f.industry.join(", ")],
    ["Size", f.size ?? ""],
    ["Stage", f.stage.join(", ")],
    ["Tech", f.tech.join(", ")],
    ["Wants", f.signals.map((t) => SIGNAL_TYPES[t]?.toLowerCase() ?? t).join(", ")],
  ];
  return parts.filter(([, v]) => v).map(([k, v]) => `${k}: ${v}`).join(" · ");
}

type Controls = { sort: string; signalType: string; location: string; size: string; stage: string };

const DEFAULT_CONTROLS: Controls = { sort: "score", signalType: "", location: "", size: "", stage: "" };

const SIGNAL_TYPES: Record<string, string> = {
  funding: "Funding",
  hiring: "Hiring",
  launch: "Launch",
  leadership_change: "Leadership change",
  expansion: "Expansion",
  partnership: "Partnership",
  tech_change: "Tech change",
  award_event: "Award / event",
};

function resultsUrl(searchId: number, c: Controls) {
  const params = new URLSearchParams({ sort: c.sort });
  if (c.signalType) params.set("signal_type", c.signalType);
  for (const key of ["location", "size", "stage"] as const) if (c[key].trim()) params.set(key, c[key].trim());
  return `/api/v1/searches/${searchId}?${params}`;
}

type IcpOption = { id: number; name: string };

const STATUS_LABELS: Record<Match["status"], string> = {
  pending: "Waiting",
  researching: "Researching...",
  done: "Researched",
  failed: "Failed",
};

export function Searches({ onOpenCompany }: { onOpenCompany?: (companyId: number) => void } = {}) {
  const [query, setQuery] = useState("");
  const [count, setCount] = useState("20");
  const [icpId, setIcpId] = useState("");
  const [icps, setIcps] = useState<IcpOption[]>([]);
  const [search, setSearch] = useState<SearchState | null>(null);
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const hiddenRef = useRef(hidden);
  hiddenRef.current = hidden;
  const [controls, setControls] = useState<Controls>(DEFAULT_CONTROLS);
  const source = useRef<EventSource | null>(null);
  const searchId = search?.id;
  const finished = search !== null && search.status !== "running";

  useEffect(() => {
    fetch("/api/v1/icps")
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: IcpOption[]) => setIcps(rows))
      .catch(() => setIcps([]));
    return () => source.current?.close();
  }, []);

  // Sorting and filtering happen on the server: refetch when a control changes or the search ends.
  useEffect(() => {
    if (searchId === undefined || (!finished && controls === DEFAULT_CONTROLS)) return;
    let current = true;
    fetch(resultsUrl(searchId, controls))
      .then((r) => (r.ok ? r.json() : null))
      .then((body: SearchState | null) => {
        if (current && body) setSearch((s) => (s && s.id === body.id ? { ...s, matches: body.matches, filters: body.filters } : s));
      })
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [searchId, finished, controls]);

  function follow(searchId: number) {
    source.current?.close();
    setHidden(new Set());
    const es = new EventSource(`/api/v1/searches/${searchId}/events`);
    source.current = es;
    es.addEventListener("match", (e) => {
      const match = JSON.parse((e as MessageEvent).data) as Match;
      // A Company that scored 0 (no fit, no signals) is not a result: drop its card.
      setHidden((h) => {
        if ((match.score === 0) === h.has(match.id)) return h;
        const next = new Set(h);
        if (match.score === 0) next.add(match.id);
        else next.delete(match.id);
        return next;
      });
      setSearch((s) => {
        if (!s) return s;
        if (match.score === 0) return { ...s, matches: s.matches.filter((m) => m.id !== match.id) };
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
        toast.error(typeof body?.detail === "string" ? body.detail : "Could not start the search; check your input", ERROR_TOAST);
        return;
      }
      setControls(DEFAULT_CONTROLS);
      setSearch(body as SearchState);
      if ((body as SearchState).status === "running") follow((body as SearchState).id);
    } catch {
      toast.error("Could not reach the server; try again", ERROR_TOAST);
    } finally {
      setBusy(false);
    }
  }

  // Announce the outcome once, when a search finishes.
  const outcome = useRef<SearchState | null>(null);
  outcome.current = search;
  const searchStatus = search?.status;
  useEffect(() => {
    const s = outcome.current;
    if (!s || s.id !== searchId) return;
    if (searchStatus === "failed") toast.error(s.error ?? "The search failed; try again", ERROR_TOAST);
    if (searchStatus === "completed") {
      const failed = s.matches.filter((m) => m.status === "failed").length;
      const hiddenCount = hiddenRef.current.size;
      toast.success(
        `Done: ${s.matches.length - failed + hiddenCount} researched` +
          `${failed ? `, ${failed} failed` : ""}` +
          `${hiddenCount ? `, ${hiddenCount} hidden with no fit or signals` : ""}.`,
      );
      if (s.error) toast.info(s.error);
    }
  }, [searchId, searchStatus]);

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
              <NativeSelect
                value={icpId}
                onChange={(e) => setIcpId(e.target.value)}
              >
                <NativeSelectOption value="">None</NativeSelectOption>
                {icps.map((i) => (
                  <NativeSelectOption key={i.id} value={i.id}>
                    {i.name}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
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
      {search && (
        <div className="flex flex-col gap-4">
          {search.status === "running" && (
            <p className="fade-in flex items-center gap-2 text-sm text-ink-soft">
              <span aria-hidden="true" className="live-dot" />
              Searching and researching…
            </p>
          )}
          {filtersSummary(search.filters) && (
            <p className="text-sm text-ink-soft">Scout understood: {filtersSummary(search.filters)}</p>
          )}
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Sort by">
              <NativeSelect
                value={controls.sort}
                onChange={(e) => setControls({ ...controls, sort: e.target.value })}
              >
                <NativeSelectOption value="score">Overall score</NativeSelectOption>
                <NativeSelectOption value="fit">Fit score</NativeSelectOption>
                <NativeSelectOption value="timing">Timing score</NativeSelectOption>
              </NativeSelect>
            </Field>
            <Field label="Signal type">
              <NativeSelect
                value={controls.signalType}
                onChange={(e) => setControls({ ...controls, signalType: e.target.value })}
              >
                <NativeSelectOption value="">Any</NativeSelectOption>
                {Object.entries(SIGNAL_TYPES).map(([value, label]) => (
                  <NativeSelectOption key={value} value={value}>
                    {label}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
            {(["location", "size", "stage"] as const).map((key) => (
              <Field key={key} label={key[0].toUpperCase() + key.slice(1)}>
                <Input
                  value={controls[key]}
                  className="w-32"
                  onChange={(e) => setControls({ ...controls, [key]: e.target.value })}
                />
              </Field>
            ))}
          </div>
          <a
            href={`/api/v1/searches/${search.id}/export.csv`}
            download
            className="self-start text-sm font-medium underline"
          >
            Export CSV
          </a>
          <ul className="flex flex-col gap-3">
            {search.matches.map((m, i) => (
              <li key={m.id} className="rise" style={stagger(i)}>
                <Card>
                  <div className="flex items-center gap-3">
                    {onOpenCompany ? (
                      <Button variant="link" className="h-auto p-0 font-medium text-foreground" onClick={() => onOpenCompany(m.company_id)}>
                        {m.name ?? m.domain}
                      </Button>
                    ) : (
                      <span className="font-medium">{m.name ?? m.domain}</span>
                    )}
                    {m.name && <span className="text-sm text-ink-soft">{m.domain}</span>}
                    <Badge key={m.status} variant="secondary" className="fade-in gap-1.5">
                      {(m.status === "researching" || m.status === "pending") && <span aria-hidden="true" className="live-dot" />}
                      {STATUS_LABELS[m.status]}
                    </Badge>
                    {m.low_data && m.status === "done" && <Badge variant="secondary">low data</Badge>}
                    {m.score !== null && (
                      <span className="ml-auto text-sm">
                        <strong>Score {m.score}</strong>
                        <span className="ml-3 text-ink-soft">Fit {m.fit_score}</span>
<span className="ml-3 text-ink-soft">Timing {m.timing_score}</span>
                      </span>
                    )}
                  </div>
                  {m.score !== null && <ScoreBar value={m.score} className="mt-2" />}
                  <Collapse open={Boolean(m.explanation || m.error)}>
                    {m.explanation && <p className="pt-1 text-sm text-ink-soft">{m.explanation}</p>}
                    {m.error && <p className="pt-1 text-sm text-ink-soft">{m.error}</p>}
                  </Collapse>
                </Card>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
