import { FlaskConical, Info } from "lucide-react";
import { Badge } from "@/components/ui/badge";

export function MockNotice({ show = true }: { show?: boolean }) {
  if (!show) return null;
  return (
    <div role="note" className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-xs text-warning">
      <FlaskConical className="mt-0.5 size-4 shrink-0" />
      <p>
        <strong>Mock data.</strong> These results come from CiteMind&apos;s deterministic mock provider, not from a real AI search
        engine. They show how the pipeline works and are not evidence about real visibility. Add an API key in the server
        environment to query real providers.
      </p>
    </div>
  );
}

export function MockBadge({ show }: { show: boolean }) {
  return show ? <Badge tone="warning">Mock</Badge> : null;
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
