"use client";
import { use } from "react";
import { ProjectNav } from "@/components/shell/project-nav";
import { useApi } from "@/lib/hooks";
import type { Project } from "@/lib/types";

export default function ProjectLayout({ children, params }: { children: React.ReactNode; params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data } = useApi<Project>(`/projects/${id}`);
  return (
    <div className="mx-auto flex max-w-[1400px] flex-col md:flex-row">
      <ProjectNav projectId={id} name={data?.name} />
      <main className="min-w-0 flex-1 p-4 md:p-6">{children}</main>
    </div>
  );
}
