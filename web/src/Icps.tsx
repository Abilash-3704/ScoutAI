import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { FormEvent, useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Alert, Chip, Field, PageHeader } from "./ui";

const SIGNALS = [
  "funding",
  "hiring",
  "launch",
  "leadership_change",
  "expansion",
  "partnership",
  "tech_change",
  "award_event",
] as const;

type Filters = {
  location: string[];
  industry: string[];
  size: string | null;
  stage: string[];
  tech: string[];
  signals: string[];
};

type Icp = {
  id: number;
  name: string;
  description: string;
  filters: Filters;
  fit_weight: number;
  timing_weight: number;
};

const LIST_FIELDS = [
  { key: "location", label: "Location" },
  { key: "industry", label: "Industry" },
  { key: "stage", label: "Stage" },
  { key: "tech", label: "Tech" },
] as const;

const splitList = (s: string) =>
  s
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);

async function errorMessage(r: Response, fallback: string) {
  const body = await r.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : fallback;
}

function Editor({
  icp,
  heading,
  onSaved,
  onClose,
}: {
  icp: Icp;
  heading: string;
  onSaved: (icp: Icp) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(icp.name);
  const [filters, setFilters] = useState<Filters>(icp.filters);
  // List fields are edited as raw comma-separated text and split on save.
  const [text, setText] = useState<Record<string, string>>(
    Object.fromEntries(LIST_FIELDS.map(({ key }) => [key, icp.filters[key].join(", ")])),
  );
  const [fit, setFit] = useState(String(icp.fit_weight));
  const [timing, setTiming] = useState(String(icp.timing_weight));
  const total = Number(fit) + Number(timing);
  const weightsOk = Number.isInteger(Number(fit)) && Number.isInteger(Number(timing)) && total === 100;

  async function save(e: FormEvent) {
    e.preventDefault();
    const edited = {
      name,
      filters: {
        ...filters,
        size: filters.size?.trim() ? filters.size.trim() : null,
        ...Object.fromEntries(LIST_FIELDS.map(({ key }) => [key, splitList(text[key])])),
      },
      fit_weight: Number(fit),
      timing_weight: Number(timing),
    };
    try {
      const r = await fetch(`/api/v1/icps/${icp.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(edited),
      });
      if (!r.ok) return toast.error(await errorMessage(r, "Could not save the ICP"), ERROR_TOAST);
      onSaved((await r.json()) as Icp);
      toast.success("ICP saved");
    } catch {
      toast.error("Could not save the ICP", ERROR_TOAST);
    }
  }

  return (
    <Card>
      <form onSubmit={save} aria-label={`Edit ${icp.name}`} className="flex flex-col gap-4">
        <h3 className="text-lg">{heading}</h3>
        <Field label="Name">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          {LIST_FIELDS.map(({ key, label }) => (
            <Field key={key} label={label}>
              <Input value={text[key]} onChange={(e) => setText({ ...text, [key]: e.target.value })} />
            </Field>
          ))}
          <Field label="Size">
            <Input value={filters.size ?? ""} onChange={(e) => setFilters({ ...filters, size: e.target.value })} />
          </Field>
        </div>
        <fieldset>
          <legend className="mb-2 text-sm font-medium">Signals</legend>
          <div className="flex flex-wrap gap-2">
            {SIGNALS.map((s) => (
              <Chip
                key={s}
                label={s}
                checked={filters.signals.includes(s)}
                onChange={(checked) =>
                  setFilters({
                    ...filters,
                    signals: SIGNALS.filter((x) => (x === s ? checked : filters.signals.includes(x))),
                  })
                }
              />
            ))}
          </div>
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Fit weight">
            <Input type="number" min={0} max={100} value={fit} onChange={(e) => setFit(e.target.value)} />
          </Field>
          <Field label="Timing weight">
            <Input type="number" min={0} max={100} value={timing} onChange={(e) => setTiming(e.target.value)} />
          </Field>
        </div>
        {!weightsOk && <Alert>Fit and timing weights must add up to 100 (now {total})</Alert>}
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={!weightsOk || !name.trim()}>
            Save ICP
          </Button>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      </form>
    </Card>
  );
}

export function Icps() {
  const [icps, setIcps] = useState<Icp[]>([]);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [justCreated, setJustCreated] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    fetch("/api/v1/icps")
      .then((r) => (r.ok ? (r.json() as Promise<Icp[]>) : null))
      .then((body) => body && setIcps(body))
      .catch(() => toast.error("Could not load your ICPs", ERROR_TOAST));
  }, [toast]);

  async function create(e: FormEvent) {
    e.preventDefault();
    setCreating(true);
    try {
      const r = await fetch("/api/v1/icps", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description }),
      });
      if (!r.ok) return toast.error(await errorMessage(r, "Could not create the ICP"), ERROR_TOAST);
      const created = (await r.json()) as Icp;
      setIcps((prev) => [...prev, created]);
      setEditingId(created.id);
      setJustCreated(true);
      setName("");
      setDescription("");
    } catch {
      toast.error("Could not create the ICP", ERROR_TOAST);
    } finally {
      setCreating(false);
    }
  }

  async function remove(icp: Icp) {
    try {
      const r = await fetch(`/api/v1/icps/${icp.id}`, { method: "DELETE" });
      if (!r.ok) return toast.error(await errorMessage(r, "Could not delete the ICP"), ERROR_TOAST);
      setIcps((prev) => prev.filter((i) => i.id !== icp.id));
      if (editingId === icp.id) setEditingId(null);
      toast.success("ICP deleted");
    } catch {
      toast.error("Could not delete the ICP", ERROR_TOAST);
    }
  }

  const editing = icps.find((i) => i.id === editingId);

  return (
    <section>
      <PageHeader title="Ideal customer profiles" />
      <form onSubmit={create} className="mb-8 flex flex-col gap-4">
        <Field label="ICP name">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Describe your ideal customer">
          <Textarea
            rows={3}
            placeholder="e.g. Series A fintechs in Germany that are hiring engineers"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        <Button type="submit" className="self-start" disabled={creating || !name.trim() || !description.trim()}>
          Create ICP
        </Button>
      </form>
      {editing && (
        <div className="mb-8">
          <Editor
            key={editing.id}
            icp={editing}
            heading={justCreated ? "Confirm the parsed filters" : `Edit ${editing.name}`}
            onSaved={(saved) => setIcps((prev) => prev.map((i) => (i.id === saved.id ? saved : i)))}
            onClose={() => {
              setEditingId(null);
              setJustCreated(false);
            }}
          />
        </div>
      )}
      <ul aria-label="Your ICPs" className="flex flex-col gap-3">
        {icps.map((icp) => (
          <li key={icp.id}>
            <Card className="flex flex-col gap-3">
              <div className="flex items-center justify-between gap-4">
                <strong className="text-base font-semibold">{icp.name}</strong>
                <div className="flex gap-2">
                  <Button
                    variant="outline"
                    className="h-8 px-4"
                    onClick={() => {
                      setEditingId(icp.id);
                      setJustCreated(false);
                    }}
                  >
                    Edit {icp.name}
                  </Button>
                  <Button variant="ghost" className="h-8 px-4" onClick={() => remove(icp)}>
                    Delete {icp.name}
                  </Button>
                </div>
              </div>
              <div
                role="img"
                aria-label={`Fit ${icp.fit_weight}, timing ${icp.timing_weight}`}
                className="flex h-1.5 overflow-hidden rounded-full bg-warm-deep"
              >
                <div className="bg-ink" style={{ width: `${icp.fit_weight}%` }} />
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant="secondary">fit {icp.fit_weight}</Badge>
                <Badge variant="secondary">timing {icp.timing_weight}</Badge>
                {icp.filters.signals.map((s) => (
                  <span key={s} className="rounded-full border border-line px-2.5 py-0.5 text-xs">
                    {s}
                  </span>
                ))}
              </div>
            </Card>
          </li>
        ))}
      </ul>
    </section>
  );
}
