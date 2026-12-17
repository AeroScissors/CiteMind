"use client";
import { CheckCircle2, CircleSlash, FlaskConical } from "lucide-react";
import { ExternalLink } from "@/components/common/json-view";
import { Note, PageHeader } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBox, Loading } from "@/components/ui/states";
import { useApi } from "@/lib/hooks";
import type { LLMStatus, ProviderStatus } from "@/lib/types";

interface ServerSettings {
  execution_mode: string;
  auth_required: boolean;
  budget_defaults: Record<string, number>;
  crawl: Record<string, unknown>;
  loop_max_iterations: number;
  experiment_min_wait_days: number;
  cache_ttl_hours: number;
  provider_requests_per_minute: number;
}

function KV({ data }: { data: Record<string, unknown> }) {
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
      {Object.entries(data).map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k.replace(/_/g, " ")}</dt>
          <dd className="text-right tabular-nums">{Array.isArray(v) ? v.join(", ") || "none" : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export default function SettingsPage() {
  const prov = useApi<{ active: string[]; providers: ProviderStatus[]; price_table_configured: string[]; note: string }>(`/providers`);
  const s = useApi<ServerSettings>(`/settings`);
  const llm = useApi<LLMStatus>(`/llm`);
  return (
    <div className="mx-auto grid max-w-4xl gap-4 p-4 md:p-6">
      <PageHeader title="Providers and server settings" description="Read-only view of the server configuration. API keys are set in the server environment and are never sent to the browser." />
      {prov.error ? <ErrorBox error={prov.error} /> : null}
      {!prov.data && !prov.error ? <Loading /> : null}
      {prov.data ? (
        <Card>
          <CardHeader>
            <CardTitle>AI search providers</CardTitle>
            <CardDescription>{prov.data.note}</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            {prov.data.providers.map((p) => (
              <div key={p.id} className="flex flex-wrap items-start gap-3 rounded-md border border-border p-3">
                {p.is_mock ? <FlaskConical className="mt-0.5 size-4 text-warning" /> : p.usable ? <CheckCircle2 className="mt-0.5 size-4 text-success" /> : <CircleSlash className="mt-0.5 size-4 text-muted" />}
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">
                    {p.label} <span className="text-xs text-muted">({p.id})</span>
                  </p>
                  <p className="text-xs text-muted">
                    Model {p.model} · {p.result_source === "api" ? "API results (may differ from the consumer app)" : p.result_source}
                    {p.key_env ? ` · key: ${p.key_env}` : ""}
                  </p>
                  {p.reason ? <p className="mt-1 text-xs text-warning">{p.reason}</p> : null}
                  {p.docs_url ? (
                    <p className="mt-1 text-xs">
                      <ExternalLink href={p.docs_url}>API documentation</ExternalLink>
                    </p>
                  ) : null}
                </div>
                <div className="flex gap-1">
                  {p.is_mock ? <Badge tone="warning">mock</Badge> : null}
                  <Badge tone={p.configured ? "success" : "neutral"}>{p.configured ? "key set" : "no key"}</Badge>
                  <Badge tone={p.enabled ? "accent" : "neutral"}>{p.enabled ? "enabled" : "disabled"}</Badge>
                </div>
              </div>
            ))}
            <p className="text-xs text-muted">
              Price table: {prov.data.price_table_configured.length ? prov.data.price_table_configured.join(", ") : "not set, so real API costs are reported as unknown (set CITEMIND_PRICE_TABLE)"}.
            </p>
          </CardContent>
        </Card>
      ) : null}
      {llm.data ? (
        <Card>
          <CardHeader>
            <CardTitle>Analysis model</CardTitle>
            <CardDescription>
              Reads crawled pages and stored answers to write the audit report, plan, content gaps and query suggestions. Its output is
              labelled model analysis and is never counted as observed search data.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            <div className="flex flex-wrap items-start gap-3 rounded-md border border-border p-3">
              {llm.data.active === "mock" ? (
                <FlaskConical className="mt-0.5 size-4 text-warning" />
              ) : llm.data.active === "nvidia" ? (
                <CheckCircle2 className="mt-0.5 size-4 text-success" />
              ) : (
                <CircleSlash className="mt-0.5 size-4 text-muted" />
              )}
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">
                  {llm.data.active === "mock" ? "Mock analysis model" : "NVIDIA NIM"} <span className="text-xs text-muted">({llm.data.model})</span>
                </p>
                <p className="text-xs text-muted">
                  {llm.data.base_url} · key: NVIDIA_API_KEY · model: NVIDIA_MODEL · JSON mode {llm.data.json_mode} · thinking{" "}
                  {llm.data.thinking ? "on" : "off"}
                </p>
                {llm.data.reason ? <p className="mt-1 text-xs text-warning">Analysis is off: {llm.data.reason}.</p> : null}
                {!llm.data.model_known ? <p className="mt-1 text-xs text-warning">This model id is not in CiteMind&apos;s checked list; limits are not applied.</p> : null}
                <p className="mt-1 text-xs">
                  <ExternalLink href={llm.data.docs_url}>Model documentation</ExternalLink>
                </p>
              </div>
              <div className="flex gap-1">
                {llm.data.active === "mock" ? <Badge tone="warning">mock</Badge> : null}
                <Badge tone={llm.data.nvidia_key_set ? "success" : "neutral"}>{llm.data.nvidia_key_set ? "key set" : "no key"}</Badge>
                <Badge tone={llm.data.active === "none" ? "neutral" : "accent"}>{llm.data.active === "none" ? "off" : "active"}</Badge>
              </div>
            </div>
            <KV
              data={{
                max_output_tokens: llm.data.max_output_tokens,
                max_concurrent_requests: llm.data.max_concurrency,
                requests_per_minute: llm.data.requests_per_minute,
                cache_hours: llm.data.cache_ttl_hours,
              }}
            />
          </CardContent>
        </Card>
      ) : null}
      {s.data ? (
        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Default run limits</CardTitle>
            </CardHeader>
            <CardContent>
              <KV data={s.data.budget_defaults} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Crawler</CardTitle>
            </CardHeader>
            <CardContent>
              <KV data={s.data.crawl} />
            </CardContent>
          </Card>
          <Card className="md:col-span-2">
            <CardHeader>
              <CardTitle>Server</CardTitle>
            </CardHeader>
            <CardContent>
              <KV
                data={{
                  execution_mode: s.data.execution_mode,
                  api_token_required: s.data.auth_required,
                  max_scheduled_runs_per_project: s.data.loop_max_iterations,
                  experiment_wait_days: s.data.experiment_min_wait_days,
                  response_cache_hours: s.data.cache_ttl_hours,
                  provider_requests_per_minute: s.data.provider_requests_per_minute,
                }}
              />
            </CardContent>
          </Card>
        </div>
      ) : null}
      <Note>To change these, edit the server&apos;s .env file (see .env.example) and restart the API and worker.</Note>
    </div>
  );
}
