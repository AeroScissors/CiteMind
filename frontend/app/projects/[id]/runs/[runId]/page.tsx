"use client";
import { CheckCircle2, Circle, CircleDashed, Loader2, Pause, RotateCcw, XCircle } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useMemo, useRef, useState } from "react";
import { AnswersNotice, PageHeader, StatusBadge, runOrigins } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { ErrorBox, Loading } from "@/components/ui/states";
import { send, streamEvents } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { AgentEvent, Run, Step } from "@/lib/types";
import { cn, usd, when } from "@/lib/utils";

const AGENT_LABEL: Record<string, string> = {
  orchestrator: "Orchestrator",
  crawler: "Crawler",
  discovery: "Discovery",
  prompt_research: "Prompt research",
  ai_search: "AI search",
  citation_intelligence: "Citation intelligence",
  competitor_intelligence: "Competitor intelligence",
  evaluation: "Evaluation",
  optimisation: "Optimisation",
  verification: "Verification",
  memory_learning: "Memory & learning",
};

function StepIcon({ status }: { status: string }) {
  if (status === "succeeded") return <CheckCircle2 className="size-4 text-success" />;
  if (status === "running") return <Loader2 className="size-4 animate-spin text-accent" />;
  if (status === "failed") return <XCircle className="size-4 text-danger" />;
  if (status === "skipped") return <CircleDashed className="size-4 text-muted" />;
  return <Circle className="size-4 text-muted" />;
}

function duration(s: Step) {
  if (!s.started_at) return "";
  const end = s.finished_at ? new Date(s.finished_at) : new Date();
  const sec = (end.getTime() - new Date(s.started_at).getTime()) / 1000;
  return sec < 60 ? `${sec.toFixed(1)}s` : `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`;
}

function summary(out: Record<string, unknown>): string {
  const parts: string[] = [];
  for (const [k, v] of Object.entries(out ?? {})) {
    if (typeof v === "number" || typeof v === "string" || typeof v === "boolean") parts.push(`${k.replace(/_/g, " ")}: ${v}`);
    else if (Array.isArray(v)) parts.push(`${k.replace(/_/g, " ")}: ${v.length}`);
    if (parts.length >= 4) break;
  }
  return parts.join(" · ");
}

function Gauge({ label, used, limit, fmt = (n: number) => String(n) }: { label: string; used: number; limit?: number; fmt?: (n: number) => string }) {
  const ratio = limit ? Math.min(1, used / limit) : 0;
  return (
    <div>
      <div className="flex justify-between text-xs">
        <span className="text-muted">{label}</span>
        <span className="tabular-nums">
          {fmt(used)}
          {limit !== undefined ? ` / ${fmt(limit)}` : ""}
        </span>
      </div>
      <div className="mt-1 h-1.5 rounded bg-surface-2" role="progressbar" aria-label={label} aria-valuenow={Math.round(ratio * 100)} aria-valuemin={0} aria-valuemax={100}>
        <div className={cn("h-1.5 rounded", ratio > 0.9 ? "bg-warning" : "bg-accent")} style={{ width: `${ratio * 100}%` }} />
      </div>
    </div>
  );
}

export default function RunPage({ params }: { params: Promise<{ id: string; runId: string }> }) {
  const { id, runId } = use(params);
  const { data: initial, error, mutate } = useApi<Run>(`/runs/${runId}`);
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [follow, setFollow] = useState(true);
  const [actionError, setActionError] = useState<unknown>(null);
  const [streamKey, setStreamKey] = useState(0);
  const logRef = useRef<HTMLDivElement>(null);
  const current = run ?? initial ?? null;

  useEffect(() => {
    const ctrl = new AbortController();
    setEvents([]);
    setStreamError(null);
    streamEvents(
      `/runs/${runId}/stream`,
      (event, data) => {
        if (event === "agent_event") setEvents((prev) => (prev.some((e) => e.id === (data as AgentEvent).id) ? prev : [...prev, data as AgentEvent]));
        else if (event === "run") setRun(data as Run);
      },
      ctrl.signal,
    ).catch((e) => {
      if (!ctrl.signal.aborted) setStreamError(e instanceof Error ? e.message : String(e));
    });
    return () => ctrl.abort();
  }, [runId, streamKey]);

  useEffect(() => {
    if (follow && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [events, follow]);

  const byStep = useMemo(() => {
    const m: Record<string, number> = {};
    for (const e of events) if (e.step) m[e.step] = (m[e.step] ?? 0) + 1;
    return m;
  }, [events]);

  if (error) return <ErrorBox error={error} />;
  if (!current) return <Loading />;
  const active = current.status === "running" || current.status === "queued";
  const u = current.usage ?? {};
  const b = current.budget ?? {};

  async function act(path: string) {
    setActionError(null);
    try {
      const r = await send<Run>("POST", path);
      setRun(r);
      await mutate();
      setStreamKey((k) => k + 1);
    } catch (e) {
      setActionError(e);
    }
  }

  return (
    <div className="grid gap-4">
      <PageHeader
        title={`Run #${current.id} · ${current.kind}`}
        description={`Started ${when(current.started_at ?? current.created_at)} · providers: ${current.providers.join(", ")}`}
        actions={
          <>
            <StatusBadge status={current.status} />
            {active ? (
              <Button variant="outline" size="sm" onClick={() => act(`/runs/${current.id}/cancel`)} disabled={current.cancel_requested}>
                <Pause /> {current.cancel_requested ? "Cancelling…" : "Cancel run"}
              </Button>
            ) : null}
            {["failed", "cancelled", "budget_exceeded"].includes(current.status) ? (
              <Button size="sm" onClick={() => act(`/runs/${current.id}/resume`)}>
                <RotateCcw /> Resume from checkpoint
              </Button>
            ) : null}
          </>
        }
      />
      <AnswersNotice origin={current.answers_origin ?? (current.uses_mock ? "simulated" : null)} origins={runOrigins(current)} />
      {actionError ? <ErrorBox error={actionError} /> : null}
      {current.error ? <ErrorBox error={`Run stopped: ${current.error}`} /> : null}
      {current.usage?.budget_exhausted ? (
        <ErrorBox error={`Budget limit reached: ${String(current.usage.budget_exhausted)}. Later prompts were not queried; metrics use the responses collected.`} />
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Card>
          <CardHeader>
            <CardTitle>Agent plan</CardTitle>
            <CardDescription>The orchestrator checkpoints each step; a resumed run continues from the first unfinished step.</CardDescription>
          </CardHeader>
          <CardContent>
            <ol className="grid gap-1">
              {(current.steps ?? []).map((s) => (
                <li key={s.name} className={cn("flex items-start gap-3 rounded-md px-2 py-2", s.status === "running" && "bg-accent-soft")}>
                  <StepIcon status={s.status} />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-medium">{AGENT_LABEL[s.agent] ?? s.agent}</span>
                      <span className="text-xs text-muted">{s.name}</span>
                      {s.attempts > 1 ? <Badge tone="warning">attempt {s.attempts}</Badge> : null}
                      {byStep[s.name] ? <span className="text-[11px] text-muted">{byStep[s.name]} events</span> : null}
                    </div>
                    {s.error ? <p className="mt-1 text-xs text-danger">{s.error}</p> : null}
                    {s.status === "succeeded" && summary(s.output) ? <p className="mt-0.5 truncate text-xs text-muted">{summary(s.output)}</p> : null}
                  </div>
                  <span className="text-xs tabular-nums text-muted">{duration(s)}</span>
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Usage and limits</CardTitle>
            <CardDescription>The run stops before exceeding any limit.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            <Gauge label="AI requests" used={Number(u.ai_requests ?? 0)} limit={b.max_ai_requests} />
            <Gauge label="Estimated cost" used={Number(u.cost_usd ?? 0)} limit={b.max_cost_usd} fmt={(n) => usd(n)} />
            {Number(u.unpriced_requests ?? 0) > 0 ? (
              <p className="text-xs text-warning">{String(u.unpriced_requests)} request(s) have no configured price, so the real cost is unknown.</p>
            ) : null}
            <Gauge label="Cached responses reused" used={Number(u.cached_requests ?? 0)} />
            <dl className="grid grid-cols-2 gap-1 text-xs">
              <dt className="text-muted">Trials per prompt</dt>
              <dd className="text-right tabular-nums">{b.trials_per_prompt}</dd>
              <dt className="text-muted">Max prompts</dt>
              <dd className="text-right tabular-nums">{b.max_prompts}</dd>
              <dt className="text-muted">Crawl pages / depth</dt>
              <dd className="text-right tabular-nums">
                {b.crawl_max_pages} / {b.crawl_max_depth}
              </dd>
              <dt className="text-muted">Time limit</dt>
              <dd className="text-right tabular-nums">{b.max_seconds}s</dd>
            </dl>
            {current.status === "succeeded" ? (
              <div className="grid gap-1 pt-2 text-sm">
                <Link className="text-accent hover:underline" href={`/projects/${id}`}>View metrics</Link>
                <Link className="text-accent hover:underline" href={`/projects/${id}/responses?run=${current.id}`}>Explore responses</Link>
                <Link className="text-accent hover:underline" href={`/projects/${id}/recommendations`}>Review recommendations</Link>
              </div>
            ) : null}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <div>
            <CardTitle>Event log</CardTitle>
            <CardDescription>Recorded by the agents as they work (live while the run is active).</CardDescription>
          </div>
          <label className="flex items-center gap-2 text-xs text-muted">
            <Switch checked={follow} onCheckedChange={setFollow} aria-label="Follow new events" /> Follow
          </label>
        </CardHeader>
        <CardContent>
          {streamError ? (
            <div className="mb-2 flex items-center gap-2">
              <ErrorBox error={`Live updates stopped: ${streamError}`} className="flex-1" />
              <Button size="sm" variant="outline" onClick={() => setStreamKey((k) => k + 1)}>Reconnect</Button>
            </div>
          ) : null}
          <div ref={logRef} className="max-h-[420px] overflow-y-auto rounded-md border border-border bg-background font-mono text-xs" aria-live="polite">
            {events.length === 0 ? <p className="p-3 text-muted">Waiting for events…</p> : null}
            {events.map((e) => (
              <div key={e.id} className={cn("flex gap-3 border-b border-border/60 px-3 py-1.5", e.level === "error" && "text-danger", e.level === "warning" && "text-warning")}>
                <span className="shrink-0 tabular-nums text-muted">{new Date(e.created_at).toLocaleTimeString()}</span>
                <span className="w-36 shrink-0 truncate text-muted">{AGENT_LABEL[e.agent ?? ""] ?? e.agent ?? ""}</span>
                <span className="min-w-0 break-words">{e.message}</span>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
