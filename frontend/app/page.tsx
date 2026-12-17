"use client";
import { ArrowRight, Plus } from "lucide-react";
import Link from "next/link";
import { MockBadge, PageHeader, StatusBadge } from "@/components/common/notices";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Empty, ErrorBox, Loading } from "@/components/ui/states";
import { useApi } from "@/lib/hooks";
import type { Project } from "@/lib/types";
import { when } from "@/lib/utils";

export default function Home() {
  const { data, error, isLoading } = useApi<Project[]>("/projects");
  return (
    <main className="mx-auto max-w-5xl p-6">
      <PageHeader
        title="Projects"
        description="Each project tracks how AI search engines describe, mention and cite one website."
        actions={
          <Button asChild>
            <Link href="/onboarding">
              <Plus /> New project
            </Link>
          </Button>
        }
      />
      {isLoading ? <Loading /> : null}
      {error ? <ErrorBox error={error} /> : null}
      {data && data.length === 0 ? (
        <Empty title="No projects yet">
          Start with your website address. CiteMind crawls only sites you confirm you are authorised to crawl.
          <div className="mt-3">
            <Button asChild size="sm">
              <Link href="/onboarding">Set up a project</Link>
            </Button>
          </div>
        </Empty>
      ) : null}
      <div className="grid gap-3">
        {data?.map((p) => (
          <Link key={p.id} href={`/projects/${p.id}`} className="group">
            <Card className="flex items-center justify-between gap-4 p-4 transition-colors group-hover:border-accent/60">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <p className="truncate font-medium">{p.name}</p>
                  {p.settings.demo ? <MockBadge show /> : null}
                </div>
                <p className="truncate text-xs text-muted">{p.website_url}</p>
              </div>
              <div className="flex items-center gap-3 text-xs text-muted">
                {p.last_run ? (
                  <>
                    <span className="hidden sm:inline">Last run {when(p.last_run.created_at)}</span>
                    <StatusBadge status={p.last_run.status} />
                  </>
                ) : (
                  <span>No runs yet</span>
                )}
                <ArrowRight className="size-4" />
              </div>
            </Card>
          </Link>
        ))}
      </div>
    </main>
  );
}
