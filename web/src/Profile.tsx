import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { FormEvent, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Field, PageHeader } from "./ui";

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

  useEffect(() => {
    fetch("/api/v1/profile")
      .then((r) => (r.ok ? (r.json() as Promise<ProfileValues>) : null))
      .then((body) => body && setValues(body))
      .catch(() => toast.error("Could not load your profile", ERROR_TOAST));
  }, [toast]);

  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await fetch("/api/v1/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
      });
      if (r.ok) toast.success("Profile saved");
      else toast.error("Could not save your profile", ERROR_TOAST);
    } catch {
      toast.error("Could not save your profile", ERROR_TOAST);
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
        </div>
      </form>
    </section>
  );
}
