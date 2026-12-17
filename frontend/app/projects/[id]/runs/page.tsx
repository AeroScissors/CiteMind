"use client";
import Link from "next/link";
import { use } from "react";
import { OriginBadge, PageHeader, StatusBadge } from "@/components/common/notices";
import { RunAuditButton } from "@/components/common/run-button";
import { Card } from "@/components/ui/card";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { Table, TBody, TD, TH, THead } from "@/components/ui/table";
import { useApi } from "@/lib/hooks";
import type { Project, Run } from "@/lib/types";
import { usd, when } from "@/lib/utils";

export default function RunsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const project = useApi<Project>(`/projects/${id}`);
  const { data, error, isLoading } = useApi<Run[]>(`/projects/${id}/runs`, { refreshInterval: 5000 });
  return (
    <div>
      <PageHeader
        title="Agent runs"
        description="Every audit, monitoring and evaluation run with its plan, usage and outcome. Open a run to watch its agents work."
        actions={project.data ? <RunAuditButton projectId={id} authorised={project.data.authorised_domains.length > 0} /> : null}
      />
      {isLoading ? <Loading /> : null}
      {error ? <ErrorBox error={error} /> : null}
      {data?.length === 0 ? <Empty title="No runs yet" /> : null}
      {data && data.length > 0 ? (
        <Card>
          <Table>
            <THead>
              <tr>
                <TH>Run</TH>
                <TH>Kind</TH>
                <TH>Status</TH>
                <TH>Providers</TH>
                <TH className="text-right">AI requests</TH>
                <TH className="text-right">Cost</TH>
                <TH>Started</TH>
              </tr>
            </THead>
            <TBody>
              {data.map((r) => (
                <tr key={r.id} className="hover:bg-surface-2">
                  <TD>
                    <Link className="text-accent hover:underline" href={`/projects/${id}/runs/${r.id}`}>
                      #{r.id}
                    </Link>
                  </TD>
                  <TD>{r.kind}</TD>
                  <TD>
                    <StatusBadge status={r.status} />
                  </TD>
                  <TD className="space-x-1">
                    {r.providers.join(", ")} <OriginBadge origin={r.answers_origin ?? (r.uses_mock ? "simulated" : null)} />
                  </TD>
                  <TD className="text-right tabular-nums">{String(r.usage.ai_requests ?? 0)}</TD>
                  <TD className="text-right tabular-nums">{r.usage.unpriced_requests ? "unknown" : usd(Number(r.usage.cost_usd ?? 0))}</TD>
                  <TD className="text-muted">{when(r.created_at)}</TD>
                </tr>
              ))}
            </TBody>
          </Table>
        </Card>
      ) : null}
    </div>
  );
}
