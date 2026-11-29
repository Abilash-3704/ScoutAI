import { FormEvent, useEffect, useState } from "react";

import { Button, Field, PageHeader, Textarea } from "./ui";

type ProfileValues = {
  what_you_sell: string;
  who_it_helps: string;
  key_benefits: string;
  proof_points: string;
};

const FIELDS: { key: keyof ProfileValues; label: string }[] = [
  { key: "what_you_sell", label: "What you sell" },
  { key: "who_it_helps", label: "Who it helps" },
  { key: "key_benefits", label: "Key benefits" },
  { key: "proof_points", label: "Proof points" },
];

const blank: ProfileValues = { what_you_sell: "", who_it_helps: "", key_benefits: "", proof_points: "" };

export function Profile() {
  const [values, setValues] = useState<ProfileValues>(blank);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/v1/profile")
      .then((r) => (r.ok ? (r.json() as Promise<ProfileValues>) : null))
      .then((body) => body && setValues(body))
      .catch(() => setStatus("Could not load your profile"));
  }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    setStatus(null);
    try {
      const r = await fetch("/api/v1/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
      });
      setStatus(r.ok ? "Saved" : "Could not save your profile");
    } catch {
      setStatus("Could not save your profile");
    }
  }

  return (
    <section>
      <PageHeader title="Seller profile" />
      <form onSubmit={save} className="flex flex-col gap-5">
        {FIELDS.map(({ key, label }) => (
          <Field key={key} label={label}>
            <Textarea
              rows={3}
              value={values[key]}
              onChange={(e) => setValues({ ...values, [key]: e.target.value })}
            />
          </Field>
        ))}
        <div className="flex items-center gap-4">
          <Button type="submit">Save profile</Button>
          {status && (
            <p role="status" className="text-sm text-ink-soft">
              {status}
            </p>
          )}
        </div>
      </form>
    </section>
  );
}
