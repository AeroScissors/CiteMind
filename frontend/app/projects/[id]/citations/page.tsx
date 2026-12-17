"use client";
import { use, useMemo, useState } from "react";
import { ExternalLink } from "@/components/common/json-view";
import { PageHeader, VerificationBadge } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/lib/hooks";
import type { Citation } from "@/lib/types";

interface Source {
  domain: string;
  classification: string;
  citations: number;
  responses: number;
  prompts: number;
  providers: string[];
  urls: [string, number][];
  support: Record<string, number>;
}
interface Node {
  id: string;
  kind: "prompt" | "brand" | "domain";
  label: string;
  classification?: string;
  is_own?: boolean;
}
interface Resp {
  run_id: number | null;
  sources: Source[];
  items: Citation[];
  network: { nodes: Node[]; edges: { source: string; target: string; weight: number }[] };
}

const CLS_TONE: Record<string, "success" | "warning" | "neutral" | "accent"> = { own: "success", competitor: "warning", third_party: "neutral" };
const CLS_COLOR: Record<string, string> = { own: "var(--success)", competitor: "var(--warning)" };

function Network({ net }: { net: Resp["network"] }) {
  const [focus, setFocus] = useState<string | null>(null);
  const layout = useMemo(() => {
    const weight: Record<string, number> = {};
    for (const e of net.edges) {
      weight[e.source] = (weight[e.source] ?? 0) + e.weight;
      weight[e.target] = (weight[e.target] ?? 0) + e.weight;
    }
    const top = (kind: string, n: number) => net.nodes.filter((x) => x.kind === kind).sort((a, b) => (weight[b.id] ?? 0) - (weight[a.id] ?? 0)).slice(0, n);
    const cols = { prompt: top("prompt", 14), domain: top("domain", 16), brand: top("brand", 10) };
    const rowH = 30;
    const height = Math.max(cols.prompt.length, cols.domain.length, cols.brand.length) * rowH + 40;
    const x = { prompt: 10, domain: 400, brand: 700 };
    const pos: Record<string, { x: number; y: number }> = {};
    (Object.keys(cols) as (keyof typeof cols)[]).forEach((k) => {
      const list = cols[k];
      const off = (height - list.length * rowH) / 2;
      list.forEach((n, i) => (pos[n.id] = { x: x[k], y: off + i * rowH + rowH / 2 }));
    });
    const edges = net.edges.filter((e) => pos[e.source] && pos[e.target]);
    const maxW = Math.max(1, ...edges.map((e) => e.weight));
    return { cols, pos, edges, height, maxW };
  }, [net]);

  if (!net.nodes.length) return <Empty title="No citations to map yet" />;
  const nodes = [...layout.cols.prompt, ...layout.cols.domain, ...layout.cols.brand];
  const linked = (id: string) => !focus || id === focus || layout.edges.some((e) => (e.source === focus && e.target === id) || (e.target === focus && e.source === id));
  return (
    <div className="overflow-x-auto">
      <svg viewBox={`0 0 900 ${layout.height}`} className="min-w-[760px]" role="img" aria-label="Network of prompts, cited domains and brands">
        <text x={10} y={14} className="fill-[var(--muted)] text-[11px]">Prompts</text>
        <text x={400} y={14} className="fill-[var(--muted)] text-[11px]">Cited domains</text>
        <text x={700} y={14} className="fill-[var(--muted)] text-[11px]">Brands mentioned with them</text>
        {layout.edges.map((e, i) => {
          const a = layout.pos[e.source];
          const b = layout.pos[e.target];
          const left = a.x < b.x ? a : b;
          const right = a.x < b.x ? b : a;
          const x1 = left.x === 10 ? 230 : left.x + 140;
          const x2 = right.x - 6;
          const on = !focus || e.source === focus || e.target === focus;
          return (
            <path
              key={i}
              d={`M${x1},${left.y} C${(x1 + x2) / 2},${left.y} ${(x1 + x2) / 2},${right.y} ${x2},${right.y}`}
              fill="none"
              stroke="var(--accent)"
              strokeOpacity={on ? 0.15 + 0.6 * (e.weight / layout.maxW) : 0.04}
              strokeWidth={1 + 3 * (e.weight / layout.maxW)}
            />
          );
        })}
        {nodes.map((n) => {
          const p = layout.pos[n.id];
          const color = n.kind === "domain" ? CLS_COLOR[n.classification ?? ""] ?? "var(--muted)" : n.kind === "brand" ? (n.is_own ? "var(--accent)" : "var(--warning)") : "var(--chart-2)";
          const label = n.label.length > 34 ? `${n.label.slice(0, 33)}…` : n.label;
          return (
            <g
              key={n.id}
              transform={`translate(${p.x},${p.y})`}
              opacity={linked(n.id) ? 1 : 0.25}
              className="cursor-pointer"
              onClick={() => setFocus(focus === n.id ? null : n.id)}
              tabIndex={0}
              role="button"
              aria-label={`${n.kind} ${n.label}`}
              onKeyDown={(ev) => (ev.key === "Enter" || ev.key === " ") && setFocus(focus === n.id ? null : n.id)}
            >
              <circle r={5} cx={n.kind === "prompt" ? 225 : 0} fill={color} />
              <text x={n.kind === "prompt" ? 0 : 10} y={4} className="fill-[var(--foreground)] text-[11px]">
                <title>{n.label}</title>
                {label}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="mt-2 text-xs text-muted">Click a node to highlight its links. Showing the most connected prompts, domains and brands.</p>
    </div>
  );
}

export default function CitationsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [cls, setCls] = useState("");
  const [support, setSupport] = useState("");
  const qs = new URLSearchParams();
  if (cls) qs.set("classification", cls);
  if (support) qs.set("support_status", support);
  const { data, error } = useApi<Resp>(`/projects/${id}/citations?${qs}`);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const supportTotals = data.items.reduce<Record<string, number>>((m, c) => ((m[c.support_status] = (m[c.support_status] ?? 0) + 1), m), {});

  return (
    <div className="grid gap-4">
      <PageHeader
        title="Citation explorer"
        description={`Sources AI search cited${data.run_id ? ` in run #${data.run_id}` : ""}. Citation accuracy is checked by fetching allowed cited pages and comparing them with the claim they were cited for.`}
      />
      <div className="flex flex-wrap items-center gap-2">
        <Select value={cls} onChange={(e) => setCls(e.target.value)} aria-label="Source type">
          <option value="">All sources</option>
          <option value="own">Your site</option>
          <option value="competitor">Competitors</option>
          <option value="third_party">Third party</option>
        </Select>
        <Select value={support} onChange={(e) => setSupport(e.target.value)} aria-label="Support status">
          <option value="">Any support status</option>
          {["supported", "partial", "unsupported", "unverifiable", "unchecked"].map((s) => (
            <option key={s} value={s}>
              {s.replace(/_/g, " ")}
            </option>
          ))}
        </Select>
        {Object.entries(supportTotals).map(([k, v]) => (
          <Badge key={k}>
            {k.replace(/_/g, " ")}: {v}
          </Badge>
        ))}
      </div>
      <Tabs defaultValue="sources">
        <TabsList>
          <TabsTrigger value="sources">Recurring sources</TabsTrigger>
          <TabsTrigger value="network">Network</TabsTrigger>
          <TabsTrigger value="all">All citations</TabsTrigger>
        </TabsList>
        <TabsContent value="sources" className="mt-3">
          <Card>
            {data.sources.length === 0 ? (
              <CardContent className="pt-4">
                <Empty title="No citations" />
              </CardContent>
            ) : (
              <Table>
                <THead>
                  <tr>
                    <TH>Domain</TH>
                    <TH>Type</TH>
                    <TH className="text-right">Citations</TH>
                    <TH className="text-right">Responses</TH>
                    <TH className="text-right">Prompts</TH>
                    <TH>Providers</TH>
                    <TH>Top pages</TH>
                  </tr>
                </THead>
                <TBody>
                  {data.sources.map((s) => (
                    <tr key={s.domain}>
                      <TD className="font-medium">{s.domain}</TD>
                      <TD>
                        <Badge tone={CLS_TONE[s.classification] ?? "neutral"}>{s.classification.replace(/_/g, " ")}</Badge>
                      </TD>
                      <TD className="text-right tabular-nums">{s.citations}</TD>
                      <TD className="text-right tabular-nums">{s.responses}</TD>
                      <TD className="text-right tabular-nums">{s.prompts}</TD>
                      <TD className="text-xs">{s.providers.join(", ")}</TD>
                      <TD className="max-w-xs text-xs">
                        {s.urls.slice(0, 3).map(([u, n]) => (
                          <p key={u} className="truncate">
                            <ExternalLink href={u} /> <span className="text-muted">×{n}</span>
                          </p>
                        ))}
                      </TD>
                    </tr>
                  ))}
                </TBody>
              </Table>
            )}
          </Card>
        </TabsContent>
        <TabsContent value="network" className="mt-3">
          <Card>
            <CardHeader>
              <CardTitle>Citation network</CardTitle>
              <CardDescription>Which prompts lead to which sources, and which brands are named alongside each source.</CardDescription>
            </CardHeader>
            <CardContent>
              <Network net={data.network} />
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="all" className="mt-3">
          <Card>
            <Table>
              <THead>
                <tr>
                  <TH>Cited page</TH>
                  <TH>Type</TH>
                  <TH>Claim it supports</TH>
                  <TH>Support check</TH>
                </tr>
              </THead>
              <TBody>
                {data.items.slice(0, 300).map((c) => (
                  <tr key={c.id}>
                    <TD className="max-w-xs text-xs">
                      <ExternalLink href={c.url}>{c.title || c.normalized_url}</ExternalLink>
                      <p className="text-muted">{c.origin}</p>
                    </TD>
                    <TD>
                      <Badge tone={CLS_TONE[c.classification] ?? "neutral"}>{c.classification.replace(/_/g, " ")}</Badge>
                    </TD>
                    <TD className="max-w-md text-xs">{c.claim_text ?? <span className="text-muted">no claim span</span>}</TD>
                    <TD className="text-xs">
                      <div className="mb-1"><VerificationBadge status={c.verification_status} reason={c.verification?.reason} /></div>
                      <Badge tone={c.support_status === "supported" ? "success" : c.support_status === "unsupported" ? "danger" : "neutral"}>
                        {c.support_status.replace(/_/g, " ")}
                        {c.support_score !== null ? ` ${Math.round(c.support_score * 100)}%` : ""}
                      </Badge>
                      {c.support_detail ? <p className="mt-1 text-muted">{c.support_detail}</p> : null}
                    </TD>
                  </tr>
                ))}
              </TBody>
            </Table>
            {data.items.length > 300 ? <p className="p-3 text-xs text-muted">Showing the first 300 of {data.items.length}.</p> : null}
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
