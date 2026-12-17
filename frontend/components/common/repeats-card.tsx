"use client";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { Definitions, Metric } from "@/lib/types";
import { pct } from "@/lib/utils";

interface Repeats {
  rounds: { round: number; value: number; n: number }[];
  round_mean: number | null;
  round_sd: number | null;
  prompt_cluster_ci: [number | null, number | null];
  prompts: number;
  warnings: string[];
}

/** Spread between repeated rounds of the same questions, and an interval
 * that treats each question as one unit (answers to one question are not
 * independent). */
export function RepeatsCard({ metrics, defs }: { metrics: (Metric | undefined)[]; defs: Definitions }) {
  const rows = metrics.filter((m): m is Metric => !!m && !!(m.details as { repeats?: Repeats }).repeats);
  if (!rows.length) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Repeated measurements</CardTitle>
        <CardDescription>
          Each question is asked in several rounds. The spread between rounds shows how much answers vary; the interval
          resamples questions, so it is wider than a simple per-answer interval.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {rows.map((m) => {
          const r = (m.details as { repeats: Repeats }).repeats;
          const [lo, hi] = r.prompt_cluster_ci;
          return (
            <div key={m.metric} className="grid gap-1" aria-label={`${defs[m.metric]?.label ?? m.metric} rounds`}>
              <p className="font-medium">{defs[m.metric]?.label ?? m.metric}</p>
              <p className="text-xs text-muted">
                {r.rounds.length} round{r.rounds.length === 1 ? "" : "s"}, {r.prompts} question{r.prompts === 1 ? "" : "s"}, {m.denominator} answers.
                {" "}Rounds: {r.rounds.map((x) => pct(x.value)).join(", ")}
                {r.round_sd !== null ? ` (mean ${pct(r.round_mean)}, SD ${pct(r.round_sd)})` : ""}.
                {lo !== null && hi !== null ? ` 95% interval over questions: ${pct(lo)} to ${pct(hi)}.` : ""}
              </p>
              {r.warnings.map((w) => (
                <p key={w} className="text-xs text-warning">{w}</p>
              ))}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}
