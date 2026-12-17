"use client";
import { Search } from "lucide-react";
import { use, useState } from "react";
import { MockBadge, Note, PageHeader } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { MemoryRecord, Strategy } from "@/lib/types";
import { when } from "@/lib/utils";

const KINDS = ["observation", "experiment_outcome", "failed_approach", "strategy_note"];

function Row({ m }: { m: MemoryRecord }) {
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge tone={m.kind === "failed_approach" ? "danger" : m.kind === "experiment_outcome" ? "accent" : "neutral"}>{m.kind.replace(/_/g, " ")}</Badge>
        {m.strategy_key ? <Badge>{m.strategy_key}</Badge> : null}
        <MockBadge show={Boolean(m.data?.is_mock)} />
        {m.similarity !== null ? <span className="text-muted">similarity {m.similarity.toFixed(2)}</span> : null}
        <span className="ml-auto text-muted">
          {m.run_id ? `run #${m.run_id} · ` : ""}
          {when(m.created_at)}
        </span>
      </div>
      <p className="mt-1 text-sm">{m.content}</p>
    </li>
  );
}

export default function MemoryPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [kind, setKind] = useState("");
  const list = useApi<MemoryRecord[]>(`/projects/${id}/memory${kind ? `?kind=${kind}` : ""}`);
  const strategies = useApi<Strategy[]>(`/projects/${id}/strategies`);
  const [q, setQ] = useState("");
  const [results, setResults] = useState<MemoryRecord[] | null>(null);
  const [err, setErr] = useState<unknown>(null);

  async function search(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    try {
      setResults(await send<MemoryRecord[]>("POST", `/projects/${id}/memory/search`, { query: q, limit: 10 }));
    } catch (x) {
      setErr(x);
    }
  }

  return (
    <div className="grid gap-4">
      <PageHeader
        title="Agent memory"
        description="What the agents have learned about this project: run summaries, experiment results and approaches that did not work. Memory adjusts which strategies are recommended first; it never changes the agents' code or models."
      />
      <Card>
        <CardHeader>
          <CardTitle>Strategy track record</CardTitle>
          <CardDescription>Posterior mean of a Beta(1,1) prior updated with experiment outcomes. More experiments make it more reliable.</CardDescription>
        </CardHeader>
        {strategies.error ? <ErrorBox error={strategies.error} /> : null}
        {strategies.data ? (
          <Table>
            <THead>
              <tr>
                <TH>Strategy</TH>
                <TH className="text-right">Improved</TH>
                <TH className="text-right">Worse</TH>
                <TH className="text-right">Inconclusive</TH>
                <TH className="text-right">Expected success</TH>
              </tr>
            </THead>
            <TBody>
              {strategies.data.map((s) => (
                <tr key={s.key}>
                  <TD>
                    {s.label} <MockBadge show={s.evidence_is_mock} />
                  </TD>
                  <TD className="text-right tabular-nums">{s.successes}</TD>
                  <TD className="text-right tabular-nums">{s.failures}</TD>
                  <TD className="text-right tabular-nums">{s.inconclusive}</TD>
                  <TD className="text-right tabular-nums">{Math.round(s.posterior_mean * 100)}%</TD>
                </tr>
              ))}
            </TBody>
          </Table>
        ) : (
          <Loading />
        )}
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Search memory</CardTitle>
          <CardDescription>Finds similar memories by meaning (pgvector) as the agents do before proposing changes.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={search} className="flex gap-2">
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. FAQ content results" aria-label="Search memory" />
            <Button type="submit" variant="outline" disabled={!q.trim()}>
              <Search /> Search
            </Button>
          </form>
          {err ? <ErrorBox error={err} className="mt-2" /> : null}
          {results ? results.length ? <ul className="mt-2 divide-y divide-border">{results.map((m) => <Row key={m.id} m={m} />)}</ul> : <p className="mt-2 text-sm text-muted">No matches.</p> : null}
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle>All memories</CardTitle>
          <Select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind">
            <option value="">All kinds</option>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {k.replace(/_/g, " ")}
              </option>
            ))}
          </Select>
        </CardHeader>
        <CardContent>
          {list.error ? <ErrorBox error={list.error} /> : null}
          {!list.data ? <Loading /> : list.data.length === 0 ? <Empty title="No memories yet" /> : <ul className="divide-y divide-border">{list.data.map((m) => <Row key={m.id} m={m} />)}</ul>}
        </CardContent>
      </Card>
      <Note>Memories from mock runs are labelled and are never used to rank strategies for runs against real providers.</Note>
    </div>
  );
}
