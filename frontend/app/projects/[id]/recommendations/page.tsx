"use client";
import { CheckCircle2, ShieldCheck, XCircle } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { ExternalLink, JsonView } from "@/components/common/json-view";
import { Note, PageHeader, StatusBadge } from "@/components/common/notices";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label, Select, Textarea } from "@/components/ui/input";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { Recommendation } from "@/lib/types";

function ProposedChange({ change }: { change: Record<string, unknown> }) {
  const type = String(change.type ?? "");
  if (type === "robots_txt")
    return (
      <div className="grid gap-1">
        <p className="text-xs text-muted">Lines to add to robots.txt</p>
        <JsonView value={String(change.add_rules ?? "")} />
      </div>
    );
  if (type === "json_ld")
    return (
      <div className="grid gap-1">
        <p className="text-xs text-muted">JSON-LD to add inside a &lt;script type=&quot;application/ld+json&quot;&gt; tag</p>
        <JsonView value={change.json_ld} />
        {Array.isArray(change.placeholders) && change.placeholders.length ? <p className="text-xs text-warning">Fill in the fields marked “Needs your input” before publishing.</p> : null}
      </div>
    );
  if (type === "faq_section" && Array.isArray(change.items))
    return (
      <ol className="grid gap-3">
        {(change.items as { question: string; draft_answer: string; answer_source: string; source_urls: string[] }[]).map((q, i) => (
          <li key={i} className="rounded-md border border-border p-3">
            <p className="text-sm font-medium">{q.question}</p>
            <p className={`mt-1 text-sm ${q.answer_source === "none" ? "text-warning" : ""}`}>{q.draft_answer}</p>
            <p className="mt-1 text-xs text-muted">
              {q.answer_source}
              {q.source_urls?.length ? ": " : ""}
              {q.source_urls?.map((u) => (
                <span key={u} className="mr-2">
                  <ExternalLink href={u} />
                </span>
              ))}
            </p>
          </li>
        ))}
      </ol>
    );
  return <JsonView value={change} />;
}

function RecCard({ r, projectId, onChanged }: { r: Recommendation; projectId: string; onChanged: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const pending = r.approval?.status === "pending";
  const checks = r.verification?.checks ?? [];

  async function decide(decision: "approve" | "reject") {
    if (!r.approval) return;
    setBusy(true);
    setErr(null);
    try {
      await send("POST", `/approvals/${r.approval.id}/decision`, { decision, note: note || null });
      onChanged();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-base">{r.title}</CardTitle>
          <StatusBadge status={r.status} />
          <Badge className="h-auto max-w-full whitespace-normal rounded-md text-left">{r.strategy_label}</Badge>
          <Badge tone="accent">priority {Math.round(r.priority * 100)}</Badge>
        </div>
        <CardDescription className="text-sm">{r.rationale}</CardDescription>
        {r.target_url ? (
          <p className="text-xs">
            Target: <ExternalLink href={r.target_url} />
          </p>
        ) : null}
      </CardHeader>
      <CardContent className="grid grid-cols-[minmax(0,1fr)] gap-3">
        <Tabs defaultValue="change" className="min-w-0">
          <TabsList>
            <TabsTrigger value="change">Proposed change</TabsTrigger>
            <TabsTrigger value="evidence">Evidence</TabsTrigger>
            <TabsTrigger value="verification">Verification ({checks.filter((c) => c.passed).length}/{checks.length})</TabsTrigger>
          </TabsList>
          <TabsContent value="change" className="mt-3">
            <ProposedChange change={r.proposed_change} />
          </TabsContent>
          <TabsContent value="evidence" className="mt-3">
            <JsonView value={r.evidence} />
          </TabsContent>
          <TabsContent value="verification" className="mt-3">
            <ul className="grid gap-1.5">
              {checks.map((c, i) => (
                <li key={i} className="flex items-start gap-2 text-sm">
                  {c.passed ? <CheckCircle2 className="mt-0.5 size-4 text-success" /> : <XCircle className="mt-0.5 size-4 text-danger" />}
                  <div>
                    <p>{c.check.replace(/_/g, " ")}</p>
                    <p className="text-xs text-muted">{typeof c.detail === "string" ? c.detail : JSON.stringify(c.detail)}</p>
                  </div>
                </li>
              ))}
              {checks.length === 0 ? <li className="text-sm text-muted">No verification recorded.</li> : null}
            </ul>
          </TabsContent>
        </Tabs>

        {pending ? (
          <div className="grid gap-2 rounded-md border border-accent/40 bg-accent-soft p-3">
            <p className="flex items-center gap-2 text-sm font-medium">
              <ShieldCheck className="size-4 text-accent" /> Approval needed
            </p>
            <p className="text-xs text-muted">
              CiteMind never changes your website. Approving records your decision and starts an experiment: you make the change yourself, mark it implemented, and CiteMind measures the result.
            </p>
            <Label htmlFor={`note-${r.id}`}>Note (optional)</Label>
            <Textarea id={`note-${r.id}`} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} className="min-h-14" />
            <div className="flex flex-wrap gap-2">
              <Button size="sm" disabled={busy} onClick={() => decide("approve")}>
                Approve and start experiment
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => decide("reject")}>
                Decline
              </Button>
            </div>
            {err ? <ErrorBox error={err} /> : null}
          </div>
        ) : r.approval ? (
          <p className="text-xs text-muted">
            {r.approval.status} by {r.approval.decided_by ?? "someone"}
            {r.approval.decision_note ? `: “${r.approval.decision_note}”` : ""}
            {r.experiment_id ? (
              <>
                {" · "}
                <Link className="text-accent hover:underline" href={`/projects/${projectId}/experiments#exp-${r.experiment_id}`}>
                  experiment #{r.experiment_id}
                </Link>
              </>
            ) : null}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

export default function RecommendationsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [status, setStatus] = useState("pending_approval");
  const { data, error, mutate } = useApi<Recommendation[]>(`/projects/${id}/recommendations${status ? `?status=${status}` : ""}`);
  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-4 [overflow-wrap:anywhere]">
      <PageHeader
        title="Optimisation recommendations"
        description="Evidence-backed changes drafted from your own pages and the AI answers collected. Nothing here invents facts: gaps are marked “Needs your input”."
        actions={
          <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="pending_approval">Awaiting approval</option>
            <option value="approved">Approved</option>
            <option value="implemented">Implemented</option>
            <option value="rejected">Declined</option>
            <option value="failed_verification">Failed verification</option>
            <option value="">All</option>
          </Select>
        }
      />
      <Note>A recommendation reaches you only after automatic verification: every number, quoted sentence and structured-data value must appear on your crawled site or in the details you gave, and the draft must contain no instruction-like text aimed at AI systems. Anything the site does not state is left as “Needs your input”. Drafts that fail are kept under “Failed verification” with the reason.</Note>
      {error ? <ErrorBox error={error} /> : null}
      {!data && !error ? <Loading /> : null}
      {data?.length === 0 ? <Empty title="Nothing here">Run an audit to get recommendations, or change the filter.</Empty> : null}
      {data?.map((r) => <RecCard key={r.id} r={r} projectId={id} onChanged={() => mutate()} />)}
    </div>
  );
}
