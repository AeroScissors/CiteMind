"use client";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { use } from "react";
import { RateBars, TrendChart } from "@/components/common/charts";
import { MetricTile } from "@/components/common/metric-tile";
import { AnswersNotice, DisclosureNote, Note, PageHeader, StatusBadge, runOrigins } from "@/components/common/notices";
import { OfferingsCard } from "@/components/common/offerings-card";
import { RepeatsCard } from "@/components/common/repeats-card";
import { RunAuditButton } from "@/components/common/run-button";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { useApi } from "@/lib/hooks";
import { byProvider, HEADLINE, overall, SECONDARY } from "@/lib/metrics";
import type { Brand, Definitions, Disclosure, Metric, Project, Run } from "@/lib/types";
import { when } from "@/lib/utils";

interface Overview {
  project: Project;
  latest_run: Run | null;
  metrics_run: Run | null;
  metrics: Metric[];
  history: Record<string, unknown>[];
  definitions: Definitions;
  open_approvals: number;
  brands: Brand[];
  data_origin?: Disclosure;
}

export default function OverviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, isLoading } = useApi<Overview>(`/projects/${id}/overview`, { refreshInterval: 10000 });
  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return null;
  const { project, metrics, definitions: defs } = data;
  const brands = Object.fromEntries(data.brands.map((b) => [b.id, b]));
  const trend = data.history.map((h, i) => ({ ...h, label: `#${h.run_id}${h.kind === "evaluation" ? " eval" : ""}` || String(i) }));
  const comp = metrics
    .filter((m) => m.metric === "competitor_visibility" && m.provider === null && m.brand_id !== null)
    .map((m) => ({ name: brands[m.brand_id!]?.name ?? `#${m.brand_id}`, value: m.value, err: [m.ci_low ?? 0, m.ci_high ?? 0] as [number, number] }));
  const own = overall(metrics, "brand_mention_rate");
  if (own) comp.unshift({ name: `${brands[own.brand_id ?? -1]?.name ?? "Your brand"} (you)`, value: own.value, err: [own.ci_low ?? 0, own.ci_high ?? 0] });
  const prov = byProvider(metrics, "brand_mention_rate").map((m) => ({ name: m.provider!, value: m.value, err: [m.ci_low ?? 0, m.ci_high ?? 0] as [number, number] }));

  return (
    <div className="grid gap-5">
      <PageHeader
        title="AI visibility overview"
        description={`How AI search engines mention and cite ${project.settings.brand_name || project.name}, measured on a fixed set of benchmark prompts with repeated trials.`}
        actions={<RunAuditButton projectId={id} authorised={project.authorised_domains.length > 0} />}
      />
      {!project.authorised_domains.length ? (
        <Note>
          Crawling is off for this project until you confirm you are authorised to crawl {project.website_url}.{" "}
          <Link className="text-accent underline" href={`/projects/${id}/settings`}>Open project settings</Link>
        </Note>
      ) : null}
      <AnswersNotice
        origin={data.metrics_run?.answers_origin ?? (data.metrics_run?.uses_mock ? "simulated" : null)}
        origins={runOrigins(data.metrics_run)}
      />
      <DisclosureNote disclosure={data.data_origin} />

      {data.latest_run ? (
        <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
          <div className="flex items-center gap-3 text-sm">
            <StatusBadge status={data.latest_run.status} />
            <span>
              Latest {data.latest_run.kind} run #{data.latest_run.id} · {when(data.latest_run.created_at)}
              {data.latest_run.current_step && data.latest_run.status === "running" ? ` · ${data.latest_run.current_step}` : ""}
            </span>
          </div>
          <Button asChild variant="outline" size="sm">
            <Link href={`/projects/${id}/runs/${data.latest_run.id}`}>
              Open run <ArrowRight />
            </Link>
          </Button>
        </Card>
      ) : null}

      {!data.metrics_run ? (
        <Empty title="No measurements yet">Run an audit to crawl the site, query AI providers with benchmark prompts and calculate metrics.</Empty>
      ) : (
        <>
          <section aria-label="Headline metrics" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {HEADLINE.map((k) => (
              <MetricTile key={k} metric={overall(metrics, k)} defs={defs} />
            ))}
          </section>
          <section aria-label="Quality metrics" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {SECONDARY.map((k) => (
              <MetricTile key={k} metric={overall(metrics, k)} defs={defs} />
            ))}
          </section>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Visibility over time</CardTitle>
                <CardDescription>One point per run. Changes show correlation with what happened between runs, not proof of cause.</CardDescription>
              </CardHeader>
              <CardContent>
                {trend.length > 1 ? (
                  <TrendChart
                    data={trend}
                    series={HEADLINE.map((k) => ({ key: k, label: defs[k]?.label ?? k }))}
                  />
                ) : (
                  <p className="py-10 text-center text-xs text-muted">The trend appears after a second run.</p>
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Mention rate: you and competitors</CardTitle>
                <CardDescription>Share of responses naming each brand, with 95% intervals. Only confirmed competitors are counted.</CardDescription>
              </CardHeader>
              <CardContent>
                <RateBars data={comp} label="Mention rate by brand" />
              </CardContent>
            </Card>
          </div>
          <RepeatsCard metrics={[overall(metrics, "brand_mention_rate"), overall(metrics, "recommendation_rate")]} defs={defs} />
          {prov.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle>Mention rate by provider</CardTitle>
                <CardDescription>Providers answer differently; results are kept separate and never merged across API and consumer sources.</CardDescription>
              </CardHeader>
              <CardContent>
                <RateBars data={prov} label="Mention rate by provider" />
              </CardContent>
            </Card>
          ) : null}
        </>
      )}

      {data.brands.some((b) => b.is_own) ? <OfferingsCard projectId={id} /> : null}

      {data.open_approvals > 0 ? (
        <Card className="flex items-center justify-between gap-3 border-accent/40 p-4">
          <p className="text-sm">
            {data.open_approvals} verified recommendation{data.open_approvals === 1 ? " is" : "s are"} waiting for your decision.
          </p>
          <Button asChild size="sm">
            <Link href={`/projects/${id}/recommendations`}>Review</Link>
          </Button>
        </Card>
      ) : null}
    </div>
  );
}
