"use client";
import { use, useMemo, useState } from "react";
import { ExternalLink, JsonView } from "@/components/common/json-view";
import { Note, PageHeader, SeverityBadge } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Select } from "@/components/ui/input";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/lib/hooks";
import type { Finding, PageRow } from "@/lib/types";
import { when } from "@/lib/utils";

interface PagesResp {
  website: null | { root_url: string; domain: string; robots_txt: string | null; sitemap_urls: string[]; ai_bot_access: Record<string, boolean>; last_crawled_at: string | null };
  pages: PageRow[];
}

export default function AuditPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const pages = useApi<PagesResp>(`/projects/${id}/pages`);
  const findings = useApi<{ run_id: number | null; findings: Finding[] }>(`/projects/${id}/findings`);
  const [sev, setSev] = useState("all");
  const [cat, setCat] = useState("all");
  const cats = useMemo(() => Array.from(new Set((findings.data?.findings ?? []).map((f) => f.category))).sort(), [findings.data]);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const f of findings.data?.findings ?? []) c[f.severity] = (c[f.severity] ?? 0) + 1;
    return c;
  }, [findings.data]);
  const shown = (findings.data?.findings ?? []).filter((f) => (sev === "all" || f.severity === sev) && (cat === "all" || f.category === cat));

  if (pages.error) return <ErrorBox error={pages.error} />;
  if (!pages.data) return <Loading />;
  const site = pages.data.website;
  if (!site)
    return (
      <div>
        <PageHeader title="Website audit" />
        <Empty title="The site has not been crawled yet">Run an audit to crawl the site and check how readable it is for AI search.</Empty>
      </div>
    );

  return (
    <div className="grid gap-4">
      <PageHeader
        title="Website audit"
        description={`${pages.data.pages.length} pages crawled from ${site.domain}${site.last_crawled_at ? ` on ${when(site.last_crawled_at)}` : ""}. Findings are deterministic checks against the crawled HTML.`}
      />
      <div className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Findings</CardTitle>
            <CardDescription>From run #{findings.data?.run_id ?? "n/a"}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {["critical", "high", "medium", "low", "info"].map((s) => (
              <button key={s} onClick={() => setSev(sev === s ? "all" : s)} className="flex items-center gap-1" aria-pressed={sev === s}>
                <SeverityBadge severity={s} />
                <span className="text-sm tabular-nums">{counts[s] ?? 0}</span>
              </button>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>AI crawler access (robots.txt)</CardTitle>
            <CardDescription>Whether each AI crawler may fetch the home page.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-1.5">
            {Object.entries(site.ai_bot_access ?? {}).map(([bot, ok]) => (
              <Badge key={bot} tone={ok ? "success" : "danger"}>
                {bot}: {ok ? "allowed" : "blocked"}
              </Badge>
            ))}
            {Object.keys(site.ai_bot_access ?? {}).length === 0 ? <span className="text-xs text-muted">No robots.txt data.</span> : null}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Sitemaps</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-1 text-xs">
            {site.sitemap_urls?.length ? site.sitemap_urls.map((u) => <ExternalLink key={u} href={u} />) : <span className="text-muted">None found</span>}
          </CardContent>
        </Card>
      </div>

      <Tabs defaultValue="findings">
        <TabsList>
          <TabsTrigger value="findings">Findings</TabsTrigger>
          <TabsTrigger value="pages">Pages</TabsTrigger>
          <TabsTrigger value="robots">robots.txt</TabsTrigger>
        </TabsList>
        <TabsContent value="findings" className="mt-3">
          <Card>
            <CardContent className="pt-4">
              <div className="mb-3 flex flex-wrap gap-2">
                <Select value={sev} onChange={(e) => setSev(e.target.value)} aria-label="Severity">
                  <option value="all">All severities</option>
                  {["critical", "high", "medium", "low", "info"].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </Select>
                <Select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">
                  <option value="all">All categories</option>
                  {cats.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </Select>
              </div>
              {shown.length === 0 ? <Empty title="No findings match" /> : null}
              <ul className="divide-y divide-border">
                {shown.map((f) => (
                  <li key={f.id} className="flex flex-wrap items-start gap-3 py-3">
                    <SeverityBadge severity={f.severity} />
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{f.title}</p>
                      <p className="mt-0.5 text-xs text-muted">{f.detail}</p>
                      {f.url ? (
                        <p className="mt-1 text-xs">
                          <ExternalLink href={f.url} />
                        </p>
                      ) : null}
                    </div>
                    <Badge>{f.category}</Badge>
                    {Object.keys(f.evidence ?? {}).length ? (
                      <Dialog>
                        <DialogTrigger className="text-xs text-accent hover:underline">Evidence</DialogTrigger>
                        <DialogContent title={f.title} description={`Check ${f.check_id}`}>
                          <JsonView value={f.evidence} />
                        </DialogContent>
                      </Dialog>
                    ) : null}
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="pages" className="mt-3">
          <Card>
            <Table>
              <THead>
                <tr>
                  <TH>Page</TH>
                  <TH>Status</TH>
                  <TH className="text-right">Words</TH>
                  <TH>Structured data</TH>
                  <TH className="text-right">Images w/o alt</TH>
                  <TH>Flags</TH>
                </tr>
              </THead>
              <TBody>
                {pages.data.pages.map((p) => (
                  <tr key={p.id}>
                    <TD className="max-w-md">
                      <p className="truncate font-medium">{p.title ?? "(no title)"}</p>
                      <p className="truncate text-xs">
                        <ExternalLink href={p.final_url || p.url} />
                      </p>
                    </TD>
                    <TD>
                      <Badge tone={p.status_code >= 400 || p.error ? "danger" : "neutral"}>{p.error ? "error" : p.status_code}</Badge>
                    </TD>
                    <TD className="text-right tabular-nums">{p.word_count}</TD>
                    <TD className="text-xs">{p.structured_data_types.join(", ") || <span className="text-muted">none</span>}</TD>
                    <TD className="text-right tabular-nums">
                      {p.images_missing_alt}/{p.images_total}
                    </TD>
                    <TD className="space-x-1">
                      {p.injection_flags.length ? <Badge tone="danger">possible prompt injection</Badge> : null}
                      {p.rendered ? <Badge>JS rendered</Badge> : null}
                    </TD>
                  </tr>
                ))}
              </TBody>
            </Table>
          </Card>
          <div className="mt-3">
            <Note>Pages flagged for possible prompt injection contain text that tries to instruct AI systems. CiteMind treats crawled text as untrusted data and never follows it.</Note>
          </div>
        </TabsContent>
        <TabsContent value="robots" className="mt-3">
          <JsonView value={site.robots_txt ?? "No robots.txt was found."} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
