import { toast } from "sonner";
import { ERROR_TOAST } from "@/components/ui/sonner";
import { useEffect, useState } from "react";

import { Card } from "@/components/ui/card";
import type { EvaluationData, MetricName } from "./api";
import { PageHeader } from "./ui";

const METRICS: { key: MetricName; label: string; hint: string }[] = [
  { key: "fact_precision", label: "Fact precision", hint: "Shown Facts that a human marked correct (goal: 95% or more)" },
  { key: "hallucination_rate", label: "Hallucination rate", hint: "Facts whose quote was not found on the page, or that a human labelled incorrect (lower is better)" },
  { key: "freshness_accuracy", label: "Signal freshness accuracy", hint: "Signals labelled recent or stale correctly" },
  { key: "claim_check_pass_rate", label: "Claim validation pass rate", hint: "Drafts where every claim passes the claim checker's structural validation: its words are in the email and it maps to a verified Fact or the seller profile. It does not judge whether the model's mapping is right" },
];

const percent = (value: number | null | undefined) => (value == null ? "n/a" : `${(value * 100).toFixed(1)}%`);
const when = (iso: string) => new Date(iso).toLocaleString();
const plural = (n: number, word: string) =>
  `${n} ${n === 1 ? word : word.endsWith("y") ? `${word.slice(0, -1)}ies` : `${word}s`}`;

/** The Evaluation page: how well Scout's research does on the labelled test set, run by run. */
export function Evaluation() {
  const [data, setData] = useState<EvaluationData | null>(null);

  useEffect(() => {
    fetch("/api/v1/evaluation")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then(setData)
      .catch(() => toast.error("Could not load the evaluation", ERROR_TOAST));
  }, []);

  if (!data) return <PageHeader title="Evaluation" />;
  const { latest, history, fact_reports: reports } = data;

  return (
    <section>
      <PageHeader title="Evaluation" />
      {latest === null ? (
        <p className="mb-8 text-sm text-ink-soft">
          No eval runs yet. Run <code>uv run python -m scout.evalcli run</code> in the backend folder to
          score the labelled test set.
        </p>
      ) : (
        <section aria-label="Latest run" className="mb-8">
          <p className="mb-3 flex flex-wrap gap-x-4 text-sm text-ink-soft">
            <span>{when(latest.created_at)}</span>
            <span>{latest.model}</span>
            <span>{latest.prompt_version}</span>
            <span>{plural(latest.companies, "company")}</span>
            <span>{latest.mode === "replay" ? "replayed from recorded model output" : "live model"}</span>
          </p>
          {latest.needs_live_run && (
            <p role="alert" className="mb-3 rounded border border-line p-2 text-sm">
              This replay used recordings made with {latest.model} and {latest.prompt_version}, but the app is now
              configured for {latest.configured_model} and {latest.configured_prompt_version}. A replay cannot
              measure that change: run <code>uv run python -m scout.evalcli run --live</code>.
            </p>
          )}
          {!!latest.details?.unlabelled_facts && (
            <p className="mb-3 text-sm text-ink-soft">
              {plural(latest.details.unlabelled_facts, "shown fact")} had no label and {latest.details.unlabelled_facts === 1 ? "was" : "were"} not
              scored for precision.
            </p>
          )}
          <div className="grid grid-cols-2 gap-3">
            {METRICS.map(({ key, label, hint }) => (
              <Card key={key} className="flex flex-col gap-1">
                <span className="text-sm text-ink-soft">{label}</span>
                <span className="font-display text-3xl">{percent(latest[key])}</span>
                <span className="text-xs text-ink-soft">{hint}</span>
              </Card>
            ))}
          </div>
        </section>
      )}

      <section aria-label="Fact reports" className="mb-8">
        <h2 className="mb-2 text-lg">Fact reports</h2>
        <p className="text-sm text-ink-soft">
          Users have filed {plural(reports.total, "report")} covering {plural(reports.facts_reported, "fact")}
          {reports.report_rate != null && ` (${percent(reports.report_rate)} of the ${reports.facts_shown} facts currently shown)`}.
          A report never changes a fact on its own.
        </p>
      </section>

      {history.length > 0 && (
        <section>
          <h2 className="mb-2 text-lg">History</h2>
          <table aria-label="Run history" className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-line text-ink-soft">
                <th className="py-2 pr-3 font-medium">Run</th>
                <th className="py-2 pr-3 font-medium">Model</th>
                <th className="py-2 pr-3 font-medium">Prompt</th>
                <th className="py-2 pr-3 font-medium">Precision</th>
                <th className="py-2 pr-3 font-medium">Hallucination</th>
                <th className="py-2 pr-3 font-medium">Freshness</th>
                <th className="py-2 font-medium">Claim validation</th>
              </tr>
            </thead>
            <tbody>
              {history.map((run) => (
                <tr key={run.id} className="border-b border-line last:border-b-0">
                  <td className="py-2 pr-3">{when(run.created_at)}</td>
                  <td className="py-2 pr-3">{run.model}</td>
                  <td className="py-2 pr-3">{run.prompt_version}</td>
                  <td className="py-2 pr-3">{percent(run.fact_precision)}</td>
                  <td className="py-2 pr-3">{percent(run.hallucination_rate)}</td>
                  <td className="py-2 pr-3">{percent(run.freshness_accuracy)}</td>
                  <td className="py-2">{percent(run.claim_check_pass_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </section>
  );
}
