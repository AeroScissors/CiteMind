"use client";
import { Check, Trash2, X } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { RateBars } from "@/components/common/charts";
import { PageHeader } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { Brand } from "@/lib/types";
import { pct } from "@/lib/utils";

interface Gap {
  prompt_id: number;
  text: string;
  competitors: string[];
  response_ids: number[];
}

export default function CompetitorsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, mutate } = useApi<{ run_id: number | null; brands: Brand[]; gaps: Gap[] }>(`/projects/${id}/competitors`);
  const [actionError, setActionError] = useState<unknown>(null);

  async function act(fn: () => Promise<unknown>) {
    setActionError(null);
    try {
      await fn();
      await mutate();
    } catch (e) {
      setActionError(e);
    }
  }

  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const confirmed = data.brands.filter((b) => b.is_own || b.confirmed);
  const candidates = data.brands.filter((b) => !b.is_own && !b.confirmed);
  const providers = Array.from(new Set(confirmed.flatMap((b) => Object.keys(b.by_provider ?? {})))).sort();
  const bars = confirmed.map((b) => ({
    name: b.is_own ? `${b.name} (you)` : b.name,
    value: b.visibility?.value ?? null,
    err: b.visibility && b.visibility.ci_low !== null && b.visibility.ci_high !== null ? ([b.visibility.ci_low, b.visibility.ci_high] as [number, number]) : undefined,
  }));

  return (
    <div className="grid gap-4">
      <PageHeader
        title="Competitor analysis"
        description="How often each brand is named across all collected answers. Bars show the share of responses that mention the brand, with a 95% Wilson interval."
      />
      {actionError ? <ErrorBox error={actionError} /> : null}
      <Card>
        <CardHeader>
          <CardTitle>Visibility in AI answers{data.run_id ? ` (run #${data.run_id})` : ""}</CardTitle>
        </CardHeader>
        <CardContent>{bars.some((b) => b.value !== null) ? <RateBars data={bars} label="Brand mention rate by brand" /> : <Empty title="No responses collected yet" />}</CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Brands tracked</CardTitle>
          <CardDescription>Competitors you named, plus ones you confirmed from AI answers.</CardDescription>
        </CardHeader>
        <Table>
          <THead>
            <tr>
              <TH>Brand</TH>
              <TH>Domain</TH>
              <TH className="text-right">Overall</TH>
              {providers.map((p) => (
                <TH key={p} className="text-right">
                  {p}
                </TH>
              ))}
              <TH />
            </tr>
          </THead>
          <TBody>
            {confirmed.map((b) => (
              <tr key={b.id}>
                <TD>
                  <span className="font-medium">{b.name}</span> {b.is_own ? <Badge tone="accent">you</Badge> : <Badge>{b.source}</Badge>}
                  {b.aliases.length ? <p className="text-xs text-muted">also: {b.aliases.join(", ")}</p> : null}
                </TD>
                <TD className="text-xs text-muted">{b.domain ?? "unknown"}</TD>
                <TD className="text-right tabular-nums">
                  {b.visibility ? `${pct(b.visibility.value)} (${b.visibility.numerator}/${b.visibility.denominator})` : "n/a"}
                </TD>
                {providers.map((p) => (
                  <TD key={p} className="text-right tabular-nums">
                    {pct(b.by_provider?.[p]?.value)}
                  </TD>
                ))}
                <TD className="text-right">
                  {!b.is_own ? (
                    <Button variant="ghost" size="sm" aria-label={`Stop tracking ${b.name}`} onClick={() => act(() => send("DELETE", `/brands/${b.id}`))}>
                      <Trash2 />
                    </Button>
                  ) : null}
                </TD>
              </tr>
            ))}
          </TBody>
        </Table>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Candidates found in AI answers</CardTitle>
          <CardDescription>Brands the AI named in answers to your prompts. Confirm the real competitors so they are tracked in metrics.</CardDescription>
        </CardHeader>
        <CardContent>
          {candidates.length === 0 ? <p className="text-sm text-muted">No unconfirmed candidates.</p> : null}
          <ul className="divide-y divide-border">
            {candidates.map((b) => (
              <li key={b.id} className="flex items-center gap-3 py-2">
                <div className="flex-1">
                  <p className="text-sm font-medium">{b.name}</p>
                  <p className="text-xs text-muted">
                    {b.domain ?? "domain unknown"} · seen in {b.visibility?.numerator ?? 0} responses
                  </p>
                </div>
                <Button size="sm" variant="outline" onClick={() => act(() => send("PATCH", `/brands/${b.id}`, { confirmed: true }))}>
                  <Check /> Track
                </Button>
                <Button size="sm" variant="ghost" onClick={() => act(() => send("DELETE", `/brands/${b.id}`))}>
                  <X /> Dismiss
                </Button>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Gaps: prompts where competitors appear and you don&apos;t</CardTitle>
        </CardHeader>
        <CardContent>
          {data.gaps.length === 0 ? <p className="text-sm text-muted">No gaps in the latest run.</p> : null}
          <ul className="divide-y divide-border">
            {data.gaps.map((g) => (
              <li key={g.prompt_id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                <Link href={`/projects/${id}/responses?prompt=${g.prompt_id}`} className="flex-1 hover:text-accent">
                  “{g.text}”
                </Link>
                {g.competitors.map((c) => (
                  <Badge key={c} tone="warning">
                    {c}
                  </Badge>
                ))}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
