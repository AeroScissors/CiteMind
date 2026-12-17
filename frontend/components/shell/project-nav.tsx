"use client";
import {
  Activity,
  Brain,
  FlaskConical,
  Gauge,
  Globe,
  Lightbulb,
  MessageSquareText,
  Network,
  Search,
  Settings2,
  Sparkles,
  Users,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const ITEMS = [
  { href: "", label: "Overview", icon: Gauge },
  { href: "/runs", label: "Agent runs", icon: Activity },
  { href: "/audit", label: "Website audit", icon: Globe },
  { href: "/responses", label: "AI responses", icon: MessageSquareText },
  { href: "/prompts", label: "Prompts", icon: Search },
  { href: "/competitors", label: "Competitors", icon: Users },
  { href: "/citations", label: "Citations", icon: Network },
  { href: "/analysis", label: "Model analysis", icon: Sparkles },
  { href: "/recommendations", label: "Recommendations", icon: Lightbulb },
  { href: "/experiments", label: "Experiments", icon: FlaskConical },
  { href: "/memory", label: "Agent memory", icon: Brain },
  { href: "/settings", label: "Project settings", icon: Settings2 },
];

export function ProjectNav({ projectId, name }: { projectId: string; name?: string }) {
  const path = usePathname();
  const base = `/projects/${projectId}`;
  return (
    <nav aria-label="Project" className="flex gap-1 overflow-x-auto border-b border-border p-2 md:w-56 md:shrink-0 md:flex-col md:overflow-visible md:border-b-0 md:border-r md:p-3">
      {name ? <p className="hidden truncate px-2 pb-2 text-xs font-semibold uppercase tracking-wide text-muted md:block">{name}</p> : null}
      {ITEMS.map(({ href, label, icon: Icon }) => {
        const full = base + href;
        const active = href === "" ? path === base : path.startsWith(full);
        return (
          <Link
            key={href}
            href={full}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex shrink-0 items-center gap-2 rounded-md px-2 py-1.5 text-sm text-muted hover:bg-surface-2 hover:text-foreground",
              active && "bg-accent-soft text-accent hover:bg-accent-soft hover:text-accent",
            )}
          >
            <Icon className="size-4" />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
