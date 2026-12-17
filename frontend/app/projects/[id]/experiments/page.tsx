"use client";
import Link from "next/link";
import { use, useState } from "react";
import { Note, PageHeader, StatusBadge } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Label, Textarea } from "@/components/ui/input";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { ApiError, send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { Definitions, Experiment, Run } from "@/lib/types";
import { pct, when } from "@/lib/utils";

const OUTCOME_TONE: Record<string, "success" | "danger" | "neutral" | "warning"> = { improved: "success", worse: "danger", no_change: "neutral", inconclusive: "warning" };

function ExperimentCard({ e, projectId, defs, onChanged }: { e: Experiment; projectId: string; defs?: Definitions; onChanged: () => void }) {
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [confirmEarly, setConfirmEarly] = useState<string | null>(null);
  const [startedRun, setStartedRun] = useState<number | null>(null);

  async function call(fn: () => Promise<unknown>) {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      onChanged();
    } catch (x) {
      setErr(x);
    } finally {
      setBusy(false);
    }
  }

  async function evaluate(allowEarly: boolean) {
    setBusy(true);
    setErr(null);
    try {
      const r = await send<{ run: Run }>("POST", `/experiments/${e.id}/evaluate`, { allow_early: allowEarly });
      setStartedRun(r.run.id);
      setConfirmEarly(null);
      onChanged();
    } catch (x) {
      if (x instanceof ApiError && x.status === 409 && !allowEarly && x.message.includes("allow_early")) setConfirmEarly(x.message);
      else setErr(x);
    } finally {
      setBusy(false);
    }
  }

  const metrics = e.result?.metrics ?? {};
  return (
    <Card id={`exp-${e.id}`}>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>Experiment #{e.id}</CardTitle>
          <StatusBadge status={e.status} />
          {e.result?.outcome ? <Badge tone={OUTCOME_TONE[e.result.outcome] ?? "neutral"}>{e.result.outcome.replace(/_/g, " ")}</Badge> : null}
          {e.result?.evaluated_early ? <Badge tone="warning">evaluated early</Badge> : null}
        </div>
        <CardDescription className="text-sm">{e.hypothesis}</CardDescription>
        <p className="text-xs text-muted">
          Baseline run #{e.baseline_run_id}
          {e.followup_run_id ? (
            <>
              {" · follow-up "}
              <Link className="text-accent hover:underline" href={`/projects/${projectId}/runs/${e.followup_run_id}`}>
                run #{e.followup_run_id}
              </Link>
            </>
          ) : null}
          {e.implemented_at ? ` · implemented ${when(e.implemented_at)}` : ""}
          {e.evaluate_after && !e.evaluated_at ? ` · ready to evaluate from ${when(e.evaluate_after)}` : ""}
        </p>
      </CardHeader>
      <CardContent className="grid gap-3">
        {e.status === "awaiting_implementation" ? (
          <div className="grid gap-2 rounded-md border border-border p-3">
            <p className="text-sm">Make the approved change on your site, then record it here. CiteMind waits {e.min_wait_days} days for AI search to notice the change before measuring.</p>
            <Label htmlFor={`impl-${e.id}`}>What you changed (optional)</Label>
            <Textarea id={`impl-${e.id}`} value={note} onChange={(x) => setNote(x.target.value)} maxLength={2000} className="min-h-14" />
            <div className="flex gap-2">
              <Button size="sm" disabled={busy} onClick={() => call(() => send("POST", `/experiments/${e.id}/implemented`, { note: note || null }))}>
                Mark as implemented
              </Button>
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => call(() => send("POST", `/experiments/${e.id}/abandon`))}>
                Abandon
              </Button>
            </div>
          </div>
        ) : null}
        {e.status === "awaiting_evaluation" || e.status === "evaluated" ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" disabled={busy} onClick={() => evaluate(false)}>
              {e.status === "evaluated" ? "Re-run evaluation" : "Run follow-up evaluation"}
            </Button>
            {e.status === "awaiting_evaluation" ? (
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => call(() => send("POST", `/experiments/${e.id}/abandon`))}>
                Abandon
              </Button>
            ) : null}
            <span className="text-xs text-muted">Re-asks the same benchmark prompts with the same providers and compares with the baseline.</span>
          </div>
        ) : null}
        {e.status === "evaluating" ? <p className="text-sm text-muted">Follow-up run in progress{startedRun ? ` (run #${startedRun})` : ""}.</p> : null}
        {err ? <ErrorBox error={err} /> : null}

        {Object.keys(metrics).length ? (
          <Table>
            <THead>
              <tr>
                <TH>Metric</TH>
                <TH className="text-right">Baseline</TH>
                <TH className="text-right">Follow-up</TH>
                <TH className="text-right">Change</TH>
                <TH className="text-right">95% interval</TH>
                <TH>Verdict</TH>
              </tr>
            </THead>
            <TBody>
              {Object.entries(metrics).map(([k, m]) => (
                <tr key={k}>
                  <TD>{defs?.[k]?.label ?? k}</TD>
                  <TD className="text-right tabular-nums">
                    {pct(m.baseline)} <span className="text-xs text-muted">n={m.baseline_n}</span>
                  </TD>
                  <TD className="text-right tabular-nums">
                    {pct(m.followup)} <span className="text-xs text-muted">n={m.followup_n}</span>
                  </TD>
                  <TD className="text-right tabular-nums">{m.difference === null ? "n/a" : `${m.difference >= 0 ? "+" : ""}${(m.difference * 100).toFixed(1)} pts`}</TD>
                  <TD className="text-right tabular-nums" title={m.p_value === null ? undefined : `z-test p=${m.p_value.toFixed(3)} (answers treated as independent)`}>
                    {m.ci_low == null || m.ci_high == null ? "n/a" : `${(m.ci_low * 100).toFixed(1)} to ${(m.ci_high * 100).toFixed(1)} pts`}
                  </TD>
                  <TD className="text-xs">{(m.verdict ?? "n/a").replace(/_/g, " ")}</TD>
                </tr>
              ))}
            </TBody>
          </Table>
        ) : null}
        {e.result?.caveats?.length ? (
          <Note>
            <ul className="list-disc pl-4">
              {e.result.caveats.map((c, i) => (
                <li key={i}>{c}</li>
              ))}
            </ul>
          </Note>
        ) : null}
      </CardContent>
      <Dialog open={confirmEarly !== null} onOpenChange={(o) => !o && setConfirmEarly(null)}>
        <DialogContent title="Evaluate before the wait ends?" description={confirmEarly ?? ""}>
          <p className="text-sm text-muted">AI search engines can take days or weeks to re-crawl a page. An early result is likely to show no change and will be labelled as early.</p>
          <div className="mt-4 flex justify-end gap-2">
            <DialogClose asChild>
              <Button variant="outline">Wait</Button>
            </DialogClose>
            <Button onClick={() => evaluate(true)} disabled={busy}>
              Evaluate now anyway
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

export default function ExperimentsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, mutate } = useApi<Experiment[]>(`/projects/${id}/experiments`, { refreshInterval: 8000 });
  const defs = useApi<Definitions>(`/metrics/definitions`);
  return (
    <div className="grid gap-4">
      <PageHeader
        title="Experiments and history"
        description="Each approved recommendation becomes a before-and-after experiment on the same benchmark prompts. Results report observed differences and significance only; they are not proof that the change caused them."
      />
      {error ? <ErrorBox error={error} /> : null}
      {!data && !error ? <Loading /> : null}
      {data?.length === 0 ? <Empty title="No experiments yet">Approve a recommendation to start one.</Empty> : null}
      {data?.map((e) => <ExperimentCard key={e.id} e={e} projectId={id} defs={defs.data} onChanged={() => mutate()} />)}
    </div>
  );
}
