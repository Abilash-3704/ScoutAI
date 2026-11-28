import { FormEvent, useEffect, useState } from "react";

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
  const [status, setStatus] = useState<string | null>(null);
  const total = Number(fit) + Number(timing);
  const weightsOk = Number.isInteger(Number(fit)) && Number.isInteger(Number(timing)) && total === 100;

  async function save(e: FormEvent) {
    e.preventDefault();
    setStatus(null);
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
      if (!r.ok) return setStatus(await errorMessage(r, "Could not save the ICP"));
      onSaved((await r.json()) as Icp);
      setStatus("Saved");
    } catch {
      setStatus("Could not save the ICP");
    }
  }

  return (
    <form onSubmit={save} aria-label={`Edit ${icp.name}`}>
      <h3>{heading}</h3>
      <p>
        <label>
          Name <input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
      </p>
      {LIST_FIELDS.map(({ key, label }) => (
        <p key={key}>
          <label>
            {label}{" "}
            <input value={text[key]} onChange={(e) => setText({ ...text, [key]: e.target.value })} />
          </label>
        </p>
      ))}
      <p>
        <label>
          Size{" "}
          <input
            value={filters.size ?? ""}
            onChange={(e) => setFilters({ ...filters, size: e.target.value })}
          />
        </label>
      </p>
      <fieldset>
        <legend>Signals</legend>
        {SIGNALS.map((s) => (
          <label key={s} style={{ marginRight: "1rem" }}>
            <input
              type="checkbox"
              checked={filters.signals.includes(s)}
              onChange={(e) =>
                setFilters({
                  ...filters,
                  signals: SIGNALS.filter((x) => (x === s ? e.target.checked : filters.signals.includes(x))),
                })
              }
            />{" "}
            {s}
          </label>
        ))}
      </fieldset>
      <p>
        <label>
          Fit weight{" "}
          <input type="number" min={0} max={100} value={fit} onChange={(e) => setFit(e.target.value)} />
        </label>{" "}
        <label>
          Timing weight{" "}
          <input type="number" min={0} max={100} value={timing} onChange={(e) => setTiming(e.target.value)} />
        </label>
      </p>
      {!weightsOk && <p role="alert">Fit and timing weights must add up to 100 (now {total})</p>}
      <button type="submit" disabled={!weightsOk || !name.trim()}>
        Save ICP
      </button>{" "}
      <button type="button" onClick={onClose}>
        Close
      </button>
      {status && <p role="status">{status}</p>}
    </form>
  );
}

export function Icps() {
  const [icps, setIcps] = useState<Icp[]>([]);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [justCreated, setJustCreated] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    fetch("/api/v1/icps")
      .then((r) => (r.ok ? (r.json() as Promise<Icp[]>) : null))
      .then((body) => body && setIcps(body))
      .catch(() => setError("Could not load your ICPs"));
  }, []);

  async function create(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setCreating(true);
    try {
      const r = await fetch("/api/v1/icps", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description }),
      });
      if (!r.ok) return setError(await errorMessage(r, "Could not create the ICP"));
      const created = (await r.json()) as Icp;
      setIcps((prev) => [...prev, created]);
      setEditingId(created.id);
      setJustCreated(true);
      setName("");
      setDescription("");
    } catch {
      setError("Could not create the ICP");
    } finally {
      setCreating(false);
    }
  }

  async function remove(icp: Icp) {
    setError(null);
    try {
      const r = await fetch(`/api/v1/icps/${icp.id}`, { method: "DELETE" });
      if (!r.ok) return setError(await errorMessage(r, "Could not delete the ICP"));
      setIcps((prev) => prev.filter((i) => i.id !== icp.id));
      if (editingId === icp.id) setEditingId(null);
    } catch {
      setError("Could not delete the ICP");
    }
  }

  const editing = icps.find((i) => i.id === editingId);

  return (
    <section>
      <h2>Ideal customer profiles</h2>
      <form onSubmit={create}>
        <p>
          <label>
            ICP name <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
        </p>
        <p>
          <label>
            Describe your ideal customer
            <br />
            <textarea
              rows={3}
              cols={60}
              placeholder="e.g. Series A fintechs in Germany that are hiring engineers"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
        </p>
        <button type="submit" disabled={creating || !name.trim() || !description.trim()}>
          Create ICP
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {editing && (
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
      )}
      <ul aria-label="Your ICPs">
        {icps.map((icp) => (
          <li key={icp.id}>
            <strong>{icp.name}</strong> (fit {icp.fit_weight} / timing {icp.timing_weight}){" "}
            <button
              onClick={() => {
                setEditingId(icp.id);
                setJustCreated(false);
              }}
            >
              Edit {icp.name}
            </button>{" "}
            <button onClick={() => remove(icp)}>Delete {icp.name}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
