import { Card } from "@/components/ui/card";
import type { Definitions, Metric } from "@/lib/types";
import { pct, usd } from "@/lib/utils";

export function MetricTile({ metric, defs, label }: { metric?: Metric; defs?: Definitions; label?: string }) {
  const def = metric ? defs?.[metric.metric] : undefined;
  const name = label ?? def?.label ?? metric?.metric ?? "";
  const isCost = metric?.metric === "api_cost";
  const value = !metric ? "n/a" : isCost ? usd(metric.value) : pct(metric.value);
  return (
    <Card className="p-4">
      <p className="text-xs text-muted">{name}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      {metric && !isCost ? (
        <p className="mt-1 text-[11px] text-muted tabular-nums">
          {metric.numerator ?? "?"} of {metric.denominator ?? "?"}
          {metric.ci_low !== null && metric.ci_high !== null ? ` · 95% CI ${pct(metric.ci_low)}–${pct(metric.ci_high)}` : ""}
        </p>
      ) : null}
      {metric && metric.value === null && !isCost ? (
        <p className="mt-1 text-[11px] text-muted">Not measurable from this run&apos;s evidence.</p>
      ) : null}
      {def ? (
        <details className="mt-2 text-[11px] text-muted">
          <summary className="cursor-pointer select-none">How it is calculated</summary>
          <p className="mt-1">{def.formula}</p>
          {def.notes ? <p className="mt-1">{def.notes}</p> : null}
        </details>
      ) : null}
    </Card>
  );
}
