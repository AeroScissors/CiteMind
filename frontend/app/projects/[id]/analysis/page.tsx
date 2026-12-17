"use client";
import { CheckCircle2, CircleAlert, Wrench } from "lucide-react";
import Link from "next/link";
import { use } from "react";
import { ExternalLink } from "@/components/common/json-view";
import { ModelAnalysisNotice, Note, OriginBadge, PageHeader } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { useApi } from "@/lib/hooks";
import type { Analysis, GroundingCheck, LLMCallRow, Prompt } from "@/lib/types";

interface Resp {
  run_id: number | null;
  note: string;
  analyses: Analysis[];
  suggested_prompts: Omit<Prompt, "latest">[];
}
interface Usage {
  totals: Record<string, { calls: number; tokens: number; avg_latency_ms: number }>;
  calls: LLMCallRow[];
}
interface Grounded {
  value: string;
  quote: string;
  url: string;
}

const STATUS_TONE = { ok: "success", needs_review: "warning", failed: "danger", skipped: "neutral" } as const;
const TITLES: Record<string, string> = {
  audit_report: "Audit report",
  plan: "Plan for the next run",
  entities: "Facts found on the site",
  suggested_queries: "Suggested search queries",
  content_gaps: "Content gaps",
  citation_analysis: "Citation sources",
};

function Checks({ checks }: { checks: GroundingCheck[] }) {
  if (!checks.length) return null;
  return (
    <ul className="mt-3 grid gap-1 border-t border-border pt-2 text-xs">
      {checks.map((c, i) => (
        <li key={i} className={c.passed ? "flex items-start gap-1.5 text-muted" : "flex items-start gap-1.5 text-warning"}>
          {c.passed ? <CheckCircle2 className="mt-0.5 size-3.5 shrink-0" /> : <CircleAlert className="mt-0.5 size-3.5 shrink-0" />}
          <span>
            {c.check.replace(/_/g, " ")}
            {c.detail ? `: ${c.detail}` : ""}
            {!c.passed ? " (removed or flagged before saving)" : ""}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Section({ a, children }: { a: Analysis; children: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>{TITLES[a.kind] ?? a.kind}</CardTitle>
          <OriginBadge origin={a.data_origin} />
          <Badge tone={STATUS_TONE[a.status]}>{a.status.replace(/_/g, " ")}</Badge>
          {a.cached ? <Badge>cached</Badge> : null}
        </div>
        <CardDescription>
          {a.provider === "mock" ? "Mock analysis model" : `NVIDIA NIM · ${a.model}`}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {a.status === "failed" ? <p className="text-sm text-danger">{a.error}</p> : children}
        <Checks checks={a.checks} />
      </CardContent>
    </Card>
  );
}

function asList<T>(v: unknown): T[] {
  return Array.isArray(v) ? (v as T[]) : [];
}

function Body({ a, pid }: { a: Analysis; pid: string }) {
  const c = a.content;
  switch (a.kind) {
    case "audit_report": {
      const pr = asList<{ title: string; why: string; recommendation_id: number | null; finding_ids: number[] }>(c.priorities);
      return (
        <div className="grid gap-3 text-sm">
          <p className="whitespace-pre-line">{String(c.summary ?? "")}</p>
          {pr.length ? (
            <ol className="grid list-decimal gap-2 pl-5">
              {pr.map((p, i) => (
                <li key={i}>
                  <p className="font-medium">{p.title}</p>
                  <p className="text-muted">{p.why}</p>
                  {p.recommendation_id ? (
                    <Link className="text-xs text-accent hover:underline" href={`/projects/${pid}/recommendations`}>
                      Recommendation #{p.recommendation_id}
                    </Link>
                  ) : null}
                </li>
              ))}
            </ol>
          ) : null}
          {asList<string>(c.caveats).length ? (
            <ul className="list-disc pl-5 text-xs text-muted">
              {asList<string>(c.caveats).map((x, i) => (
                <li key={i}>{x}</li>
              ))}
            </ul>
          ) : null}
        </div>
      );
    }
    case "plan": {
      const calls = asList<{ tool: string; arguments: Record<string, unknown>; ok: boolean }>(c.tool_calls);
      return (
        <div className="grid gap-2 text-sm">
          <p>
            Focus: {asList<string>(c.focus_strategies).map((s) => s.replace(/_/g, " ")).join(", ") || "no strategy chosen"} · next run:{" "}
            {String(c.next_run)}
          </p>
          <p className="text-muted">{String(c.reason ?? "")}</p>
          {asList<number>(c.boosted_recommendation_ids).length ? (
            <p className="text-xs text-muted">
              Priority raised by 10% on {asList<number>(c.boosted_recommendation_ids).length} recommendation(s). Every change still needs your
              approval.
            </p>
          ) : null}
          {calls.length ? (
            <div className="flex flex-wrap gap-1 pt-1">
              {calls.map((t, i) => (
                <Badge key={i} tone={t.ok ? "neutral" : "danger"} title={JSON.stringify(t.arguments)}>
                  <Wrench className="mr-1 size-3" />
                  {t.tool}
                  {t.ok ? "" : " (refused)"}
                </Badge>
              ))}
            </div>
          ) : null}
        </div>
      );
    }
    case "entities": {
      const rows = [...asList<Grounded>(c.services).map((x) => ["Service", x] as const), ...asList<Grounded>(c.locations).map((x) => ["Location", x] as const), ...asList<Grounded>(c.facts).map((x) => ["Fact", x] as const)];
      return rows.length ? (
        <Table>
          <THead>
            <tr>
              <TH>Kind</TH>
              <TH>Value</TH>
              <TH>Quote from the page</TH>
            </tr>
          </THead>
          <TBody>
            {rows.map(([k, x], i) => (
              <tr key={i}>
                <TD>{k}</TD>
                <TD>{x.value}</TD>
                <TD className="text-xs text-muted">
                  “{x.quote}” <ExternalLink href={x.url}>page</ExternalLink>
                </TD>
              </tr>
            ))}
          </TBody>
        </Table>
      ) : (
        <p className="text-sm text-muted">No facts with a supporting quote were found.</p>
      );
    }
    case "suggested_queries": {
      const items = asList<{ text: string; intent: string; why: string }>(c.items);
      return items.length ? (
        <ul className="grid gap-1.5 text-sm">
          {items.map((q, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-2">
              <Badge>{q.intent}</Badge>
              <span>{q.text}</span>
              {q.why ? <span className="text-xs text-muted">{q.why}</span> : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No new queries.</p>
      );
    }
    case "content_gaps": {
      const items = asList<{ topic: string; why: string; suggestion: string; prompt_ids: number[]; target_url: string | null }>(c.items);
      return items.length ? (
        <ul className="grid gap-2 text-sm">
          {items.map((g, i) => (
            <li key={i}>
              <p className="font-medium">
                {g.topic} <Badge>{g.suggestion.replace(/_/g, " ")}</Badge>
              </p>
              <p className="text-muted">{g.why}</p>
              <p className="text-xs text-muted">
                Linked to {g.prompt_ids.length} benchmark prompt(s){g.target_url ? ` · ${g.target_url}` : ""}
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No gaps tied to benchmark prompts.</p>
      );
    }
    case "citation_analysis": {
      const src = asList<{ domain: string; role: string; observation: string }>(c.sources);
      return (
        <div className="grid gap-2 text-sm">
          <p>{String(c.summary ?? "")}</p>
          <ul className="grid gap-1">
            {src.map((s, i) => (
              <li key={i}>
                <span className="font-medium">{s.domain}</span> <Badge>{s.role.replace(/_/g, " ")}</Badge> <span className="text-muted">{s.observation}</span>
              </li>
            ))}
          </ul>
        </div>
      );
    }
    default:
      return <pre className="overflow-x-auto text-xs">{JSON.stringify(c, null, 2)}</pre>;
  }
}

const ORDER = ["audit_report", "plan", "content_gaps", "entities", "suggested_queries", "citation_analysis"];

export default function AnalysisPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error } = useApi<Resp>(`/projects/${id}/analyses`);
  const usage = useApi<Usage>(data?.run_id ? `/projects/${id}/llm-usage?run_id=${data.run_id}` : null);
  const rows = [...(data?.analyses ?? [])].sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));
  const mock = rows.some((a) => a.is_mock);
  const ok = usage.data?.totals.ok;
  return (
    <div className="grid gap-4">
      <PageHeader
        title="Model analysis"
        description="What the analysis model read from the crawled pages and the stored AI answers: an audit report, a plan, content gaps, facts and suggested queries."
      />
      {error ? <ErrorBox error={error} /> : null}
      {!data && !error ? <Loading /> : null}
      {data ? <ModelAnalysisNotice mock={mock} text={data.note} /> : null}
      {data && !rows.length ? (
        <Empty title="No model analysis yet">
          Run an audit. Analysis runs when NVIDIA_API_KEY is set on the server, or with CITEMIND_LLM_PROVIDER=mock for a labelled demo.
        </Empty>
      ) : null}
      {ok ? (
        <p className="text-xs text-muted">
          Run #{data?.run_id}: {ok.calls} model call(s), {ok.tokens.toLocaleString()} tokens, average {ok.avg_latency_ms} ms
          {usage.data?.totals.cached ? ` · ${usage.data.totals.cached.calls} served from cache` : ""}
          {usage.data?.totals.error ? ` · ${usage.data.totals.error.calls} failed` : ""}
        </p>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-2">
        {rows.map((a) => (
          <Section key={a.id} a={a}>
            <Body a={a} pid={id} />
          </Section>
        ))}
      </div>
      {data?.suggested_prompts.length ? (
        <Note>
          {data.suggested_prompts.length} suggested quer{data.suggested_prompts.length === 1 ? "y is" : "ies are"} saved on the{" "}
          <Link className="text-accent hover:underline" href={`/projects/${id}/prompts`}>
            Prompts
          </Link>{" "}
          page switched off. They are model suggestions, not real user searches; switch one on to include it in the next run.
        </Note>
      ) : null}
    </div>
  );
}
