import { FlaskConical, Info, Sparkles } from "lucide-react";
import { Badge } from "@/components/ui/badge";

export function MockNotice({ show = true }: { show?: boolean }) {
  if (!show) return null;
  return (
    <div role="note" className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-xs text-warning">
      <FlaskConical className="mt-0.5 size-4 shrink-0" />
      <p>
        <strong>Simulated data.</strong> These answers come from CiteMind&apos;s deterministic mock provider, not from a real AI
        search engine. They show how the pipeline works and are not evidence about real visibility, rankings or citations.
        Add an API key in the server environment to collect observed answers from real providers.
      </p>
    </div>
  );
}

export function MockBadge({ show }: { show: boolean }) {
  return show ? (
    <Badge tone="warning" title="Simulated by the mock provider, not observed from a real AI search engine">
      Simulated
    </Badge>
  ) : null;
}

const ORIGIN: Record<string, { label: string; tone: "success" | "warning" | "accent"; title: string }> = {
  observed: { label: "Observed", tone: "success", title: "Returned by a real provider API" },
  simulated: { label: "Simulated", tone: "warning", title: "Produced by the mock provider" },
  model_analysis: { label: "Model analysis", tone: "accent", title: "A language model's reading of the evidence, not search data" },
  model_analysis_mock: { label: "Mock analysis", tone: "warning", title: "Produced by the mock analysis model" },
};

export function OriginBadge({ origin }: { origin?: string | null }) {
  const o = origin ? ORIGIN[origin] : undefined;
  return o ? (
    <Badge tone={o.tone} title={o.title}>
      {o.label}
    </Badge>
  ) : null;
}

export function ModelAnalysisNotice({ mock, text }: { mock: boolean; text: string }) {
  return (
    <div role="note" className="flex items-start gap-2 rounded-md border border-accent/40 bg-accent-soft p-3 text-xs text-accent">
      <Sparkles className="mt-0.5 size-4 shrink-0" />
      <p>
        <strong>{mock ? "Mock model analysis." : "Model analysis."}</strong> {text}
        {mock ? " This run used the labelled mock analysis model, so the text only shows the format." : ""}
      </p>
    </div>
  );
}

export function Note({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2 rounded-md border border-border bg-surface-2 p-3 text-xs text-muted">
      <Info className="mt-0.5 size-4 shrink-0" />
      <div>{children}</div>
    </div>
  );
}

const RUN_TONE: Record<string, "neutral" | "accent" | "success" | "warning" | "danger"> = {
  queued: "neutral",
  pending: "neutral",
  running: "accent",
  succeeded: "success",
  skipped: "neutral",
  failed: "danger",
  cancelled: "warning",
  budget_exceeded: "warning",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={RUN_TONE[status] ?? "neutral"}>{status.replace(/_/g, " ")}</Badge>;
}

const SEV: Record<string, "danger" | "warning" | "accent" | "neutral"> = {
  critical: "danger",
  high: "danger",
  medium: "warning",
  low: "accent",
  info: "neutral",
};

export function SeverityBadge({ severity }: { severity: string }) {
  return <Badge tone={SEV[severity] ?? "neutral"}>{severity}</Badge>;
}

export function PageHeader({ title, description, actions }: { title: string; description?: string; actions?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description ? <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}
