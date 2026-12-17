"use client";
import Link from "next/link";
import { use, useMemo, useState } from "react";
import { PageHeader } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Select } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { Prompt } from "@/lib/types";
import { pct } from "@/lib/utils";

const INTENTS = ["commercial", "informational", "comparison", "local", "brand"] as const;

export default function PromptsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data, error, mutate } = useApi<Prompt[]>(`/projects/${id}/prompts`);
  const [text, setText] = useState("");
  const [intent, setIntent] = useState<string>("commercial");
  const [topic, setTopic] = useState("");
  const [formError, setFormError] = useState<unknown>(null);
  const [rowError, setRowError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("all");

  const byIntent = useMemo(() => {
    const m: Record<string, number> = {};
    for (const p of data ?? []) if (p.is_active) m[p.intent] = (m[p.intent] ?? 0) + 1;
    return m;
  }, [data]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setFormError(null);
    try {
      await send("POST", `/projects/${id}/prompts`, { text, intent, topic, is_benchmark: true });
      setText("");
      setTopic("");
      await mutate();
    } catch (err) {
      setFormError(err);
    } finally {
      setBusy(false);
    }
  }

  async function patch(p: Prompt, body: Partial<Prompt>) {
    setRowError(null);
    try {
      await send("PATCH", `/prompts/${p.id}`, body);
      await mutate();
    } catch (err) {
      setRowError(err);
    }
  }

  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const rows = data.filter((p) => filter === "all" || p.intent === filter);

  return (
    <div className="grid gap-4">
      <PageHeader
        title="Prompt intelligence"
        description="The questions CiteMind asks AI search engines. Benchmark prompts stay fixed between runs so results can be compared over time."
      />
      <div className="flex flex-wrap gap-2">
        {INTENTS.map((i) => (
          <button key={i} onClick={() => setFilter(filter === i ? "all" : i)} aria-pressed={filter === i}>
            <Badge tone={filter === i ? "accent" : "neutral"}>
              {i}: {byIntent[i] ?? 0}
            </Badge>
          </button>
        ))}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Add a prompt</CardTitle>
          <CardDescription>Write it the way a customer would ask an AI assistant.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={add} className="grid gap-3 md:grid-cols-[1fr_160px_200px_auto] md:items-end">
            <div className="grid gap-1">
              <Label htmlFor="ptext">Prompt</Label>
              <Input id="ptext" value={text} onChange={(e) => setText(e.target.value)} placeholder="Where can I get my e-bike serviced in Leeds?" required minLength={5} maxLength={500} />
            </div>
            <div className="grid gap-1">
              <Label htmlFor="pintent">Intent</Label>
              <Select id="pintent" value={intent} onChange={(e) => setIntent(e.target.value)}>
                {INTENTS.map((i) => (
                  <option key={i}>{i}</option>
                ))}
              </Select>
            </div>
            <div className="grid gap-1">
              <Label htmlFor="ptopic">Topic (optional)</Label>
              <Input id="ptopic" value={topic} onChange={(e) => setTopic(e.target.value)} maxLength={200} />
            </div>
            <Button type="submit" disabled={busy || text.trim().length < 5}>
              {busy ? "Adding…" : "Add prompt"}
            </Button>
          </form>
          {formError ? <ErrorBox error={formError} className="mt-3" /> : null}
        </CardContent>
      </Card>
      {rowError ? <ErrorBox error={rowError} /> : null}
      {rows.length === 0 ? (
        <Empty title="No prompts yet">Prompts are generated during the first audit, or you can add your own above.</Empty>
      ) : (
        <Card>
          <Table>
            <THead>
              <tr>
                <TH>Prompt</TH>
                <TH>Intent</TH>
                <TH>Source</TH>
                <TH className="text-right">Latest mention rate</TH>
                <TH className="text-right">Cited</TH>
                <TH>Benchmark</TH>
                <TH>Active</TH>
              </tr>
            </THead>
            <TBody>
              {rows.map((p) => (
                <tr key={p.id} className={p.is_active ? "" : "opacity-60"}>
                  <TD className="max-w-lg">
                    <Link href={`/projects/${id}/responses?prompt=${p.id}`} className="hover:text-accent">
                      {p.text}
                    </Link>
                    {p.topic ? <p className="text-xs text-muted">{p.topic}</p> : null}
                  </TD>
                  <TD>
                    <Badge>{p.intent}</Badge>
                  </TD>
                  <TD className="text-xs text-muted">
                    {p.source.startsWith("model_suggested") ? (
                      <Badge tone={p.source.endsWith("_mock") ? "warning" : "accent"} title="Suggested by the analysis model, not a real user search">
                        {p.source.endsWith("_mock") ? "mock model suggestion" : "model suggestion"}
                      </Badge>
                    ) : (
                      p.source
                    )}
                  </TD>
                  <TD className="text-right tabular-nums">
                    {p.latest ? `${pct(p.latest.mention_rate)} (${p.latest.mentioned}/${p.latest.responses})` : <span className="text-muted">not run</span>}
                  </TD>
                  <TD className="text-right tabular-nums">{p.latest ? `${p.latest.cited}/${p.latest.responses}` : ""}</TD>
                  <TD>
                    <Switch checked={p.is_benchmark} onCheckedChange={(v) => patch(p, { is_benchmark: v })} aria-label={`Benchmark: ${p.text}`} />
                  </TD>
                  <TD>
                    <Switch checked={p.is_active} onCheckedChange={(v) => patch(p, { is_active: v })} aria-label={`Active: ${p.text}`} />
                  </TD>
                </tr>
              ))}
            </TBody>
          </Table>
        </Card>
      )}
    </div>
  );
}
