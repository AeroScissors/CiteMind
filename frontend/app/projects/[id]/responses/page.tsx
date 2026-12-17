"use client";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, use, useMemo, useState } from "react";
import { ExternalLink, JsonView } from "@/components/common/json-view";
import { AnswersNotice, MentionClassBadge, OriginBadge, PageHeader, VerificationBadge } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { useApi } from "@/lib/hooks";
import type { AIResponse, Mention, Prompt } from "@/lib/types";
import { usd, when } from "@/lib/utils";

const PAGE = 20;

function escapeRe(s: string) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Highlights brand names in the response text. The text is untrusted, so it
 * is only ever rendered as React text nodes. */
function Highlighted({ text, mentions }: { text: string; mentions: Mention[] }) {
  const names = mentions.filter((m) => m.brand).map((m) => ({ name: m.brand as string, own: m.is_own }));
  if (!names.length) return <>{text}</>;
  const re = new RegExp(`(${names.map((n) => escapeRe(n.name)).join("|")})`, "gi");
  const own = new Set(names.filter((n) => n.own).map((n) => n.name.toLowerCase()));
  return (
    <>
      {text.split(re).map((part, i) =>
        i % 2 === 1 ? (
          <mark key={i} className={own.has(part.toLowerCase()) ? "rounded bg-accent-soft px-0.5 text-accent" : "rounded bg-warning/15 px-0.5 text-warning"}>
            {part}
          </mark>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  );
}

function RawDialog({ id }: { id: number }) {
  const [open, setOpen] = useState(false);
  const { data, error } = useApi<AIResponse>(open ? `/responses/${id}` : null);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger className="text-xs text-accent hover:underline">Raw evidence</DialogTrigger>
      <DialogContent title={`Response #${id}: raw provider payload`} description="Stored exactly as returned (secrets removed). This is the evidence the metrics are computed from.">
        {error ? <ErrorBox error={error} /> : !data ? <Loading /> : <JsonView value={data.raw} />}
      </DialogContent>
    </Dialog>
  );
}

function ResponseCard({ r }: { r: AIResponse }) {
  const own = r.mentions.find((m) => m.is_own);
  return (
    <Card>
      <CardContent className="grid gap-3 pt-4">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Badge tone="accent">{r.provider}</Badge>
          <span className="text-muted">{r.model_version ?? r.model}</span>
          <Badge>{r.result_source === "api" ? "API result" : r.result_source}</Badge>
          <span className="text-muted">trial {r.trial_index + 1}</span>
          {r.error ? (
            <Badge tone="danger" title="The request failed, so there is no answer to label">request failed</Badge>
          ) : (
            <OriginBadge origin={r.data_origin ?? (r.is_mock ? "simulated" : "observed")} />
          )}
          {r.from_cache ? <Badge>cached</Badge> : null}
          {r.injection_flags.length ? <Badge tone="danger">injection-like text in answer</Badge> : null}
          <span className="ml-auto text-muted">{when(r.created_at)}</span>
        </div>
        <p className="text-sm font-medium">“{r.prompt}”</p>
        {r.error ? (
          <ErrorBox error={`Provider error: ${r.error}`} />
        ) : (
          <div className="max-h-64 overflow-y-auto whitespace-pre-wrap rounded-md bg-surface-2 p-3 text-sm leading-relaxed">
            <Highlighted text={r.text} mentions={r.mentions} />
          </div>
        )}
        <div className="flex flex-wrap gap-1.5 text-xs">
          {own ? (
            <>
              <Badge tone="success" title={own.match?.reason ? `Matched “${own.match.form}”: ${own.match.reason}` : undefined}>
                your brand mentioned{own.list_rank ? `, ranked #${own.list_rank}` : ""}
              </Badge>
              <MentionClassBadge value={own.mention_class ?? (own.recommended ? "recommended" : "descriptive")} />
            </>
          ) : (
            <Badge tone="danger">your brand not mentioned</Badge>
          )}
          {r.mentions
            .filter((m) => !m.is_own)
            .map((m) => (
              <span key={m.brand_id} className="inline-flex items-center gap-1">
                <Badge tone="warning">
                  {m.brand}
                  {m.list_rank ? ` #${m.list_rank}` : ""}
                </Badge>
                <MentionClassBadge value={m.mention_class} />
              </span>
            ))}
        </div>
        {r.citations.length ? (
          <div>
            <p className="mb-1 text-xs font-medium text-muted">Citations ({r.citations.length})</p>
            <ol className="grid gap-1 text-xs">
              {r.citations.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-2">
                  <Badge tone={c.classification === "own" ? "success" : c.classification === "competitor" ? "warning" : "neutral"}>{c.classification}</Badge>
                  <ExternalLink href={c.url}>{c.title || c.domain}</ExternalLink>
                  <span className="text-muted">{c.domain}</span>
                  <VerificationBadge status={c.verification_status} reason={c.verification?.reason} />
                </li>
              ))}
            </ol>
          </div>
        ) : (
          <p className="text-xs text-muted">No citations returned.</p>
        )}
        <div className="flex flex-wrap items-center gap-3 border-t border-border pt-2 text-xs text-muted">
          {r.search_queries.length ? <span>Searched: {r.search_queries.join("; ")}</span> : null}
          <span>
            Tokens {r.input_tokens ?? "?"} in / {r.output_tokens ?? "?"} out
          </span>
          <span>Cost {usd(r.cost_usd)}</span>
          {r.latency_ms !== null ? <span>{r.latency_ms} ms</span> : null}
          <span className="ml-auto">
            <RawDialog id={r.id} />
          </span>
        </div>
      </CardContent>
    </Card>
  );
}

function Explorer({ id }: { id: string }) {
  const sp = useSearchParams();
  const [provider, setProvider] = useState("");
  const [promptId, setPromptId] = useState(sp.get("prompt") ?? "");
  const [mentioned, setMentioned] = useState("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const runParam = sp.get("run");
  const prompts = useApi<Prompt[]>(`/projects/${id}/prompts`);
  const qs = useMemo(() => {
    const u = new URLSearchParams({ offset: String(offset), limit: String(PAGE) });
    if (runParam) u.set("run_id", runParam);
    if (provider) u.set("provider", provider);
    if (promptId) u.set("prompt_id", promptId);
    if (mentioned) u.set("mentioned", mentioned);
    if (query) u.set("q", query);
    return u.toString();
  }, [offset, runParam, provider, promptId, mentioned, query]);
  const { data, error, isLoading } = useApi<{ run_id: number | null; total: number; items: AIResponse[] }>(`/projects/${id}/responses?${qs}`);
  const providers = Array.from(new Set((data?.items ?? []).map((r) => r.provider)));
  const origins = Array.from(new Set((data?.items ?? []).filter((r) => !r.error).map((r) => r.data_origin ?? (r.is_mock ? "simulated" : "observed"))));

  return (
    <div className="grid gap-4">
      <PageHeader
        title="AI response explorer"
        description={`Every answer collected${data?.run_id ? ` in run #${data.run_id}` : ""}, with the brands it named and the sources it cited. ${data ? `${data.total} responses match.` : ""}`}
      />
      <AnswersNotice origins={origins} />
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setOffset(0);
          setQuery(q);
        }}
      >
        <Select value={promptId} onChange={(e) => { setPromptId(e.target.value); setOffset(0); }} aria-label="Prompt" className="max-w-xs">
          <option value="">All prompts</option>
          {(prompts.data ?? []).map((p) => (
            <option key={p.id} value={p.id}>
              {p.text.slice(0, 70)}
            </option>
          ))}
        </Select>
        <Select value={provider} onChange={(e) => { setProvider(e.target.value); setOffset(0); }} aria-label="Provider">
          <option value="">All providers</option>
          {Array.from(new Set([...providers, provider].filter(Boolean))).map((p) => (
            <option key={p}>{p}</option>
          ))}
        </Select>
        <Select value={mentioned} onChange={(e) => { setMentioned(e.target.value); setOffset(0); }} aria-label="Brand mention">
          <option value="">Mentioned or not</option>
          <option value="true">Brand mentioned</option>
          <option value="false">Brand not mentioned</option>
        </Select>
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search answer text" className="w-56" aria-label="Search answer text" />
        <Button type="submit" variant="outline">Search</Button>
      </form>
      {isLoading ? <Loading /> : null}
      {error ? <ErrorBox error={error} /> : null}
      {data && data.items.length === 0 ? <Empty title="No responses match">Run an audit, or change the filters.</Empty> : null}
      <div className="grid gap-3">{data?.items.map((r) => <ResponseCard key={r.id} r={r} />)}</div>
      {data && data.total > PAGE ? (
        <div className="flex items-center justify-center gap-3 text-sm">
          <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
            <ChevronLeft /> Previous
          </Button>
          <span className="text-muted tabular-nums">
            {offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}
          </span>
          <Button variant="outline" size="sm" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>
            Next <ChevronRight />
          </Button>
        </div>
      ) : null}
    </div>
  );
}

export default function ResponsesPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <Suspense fallback={<Loading />}>
      <Explorer id={id} />
    </Suspense>
  );
}
