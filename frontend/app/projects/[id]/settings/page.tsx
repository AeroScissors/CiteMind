"use client";
import { Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { use, useEffect, useState } from "react";
import { Note, PageHeader } from "@/components/common/notices";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { ErrorBox, Loading } from "@/components/ui/states";
import { send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { Project } from "@/lib/types";
import { hostOf } from "@/lib/utils";

const BUDGET_FIELDS: { key: string; label: string; step?: string }[] = [
  { key: "max_ai_requests", label: "Max AI requests per run" },
  { key: "max_cost_usd", label: "Max estimated cost per run (USD)", step: "0.01" },
  { key: "trials_per_prompt", label: "Trials per prompt" },
  { key: "max_prompts", label: "Max prompts per run" },
  { key: "crawl_max_pages", label: "Max pages to crawl" },
  { key: "crawl_max_depth", label: "Max crawl depth" },
  { key: "max_seconds", label: "Time limit (seconds)" },
  { key: "max_retries", label: "Retries per step" },
];

export default function ProjectSettings({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const { data, error, mutate } = useApi<Project>(`/projects/${id}`);
  const defaults = useApi<{ budget_defaults: Record<string, number>; loop_max_iterations: number; execution_mode: string }>(`/settings`);
  const [form, setForm] = useState<{
    name: string;
    business_description: string;
    brand_name: string;
    aliases: string;
    category: string;
    location: string;
    competitors: { name: string; domain: string }[];
    budget: Record<string, string>;
    monitoring: { enabled: boolean; interval_hours: string; max_runs: string };
  } | null>(null);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!data || form) return;
    const s = data.settings ?? {};
    setForm({
      name: data.name,
      business_description: data.business_description ?? "",
      brand_name: s.brand_name ?? "",
      aliases: (s.aliases ?? []).join(", "),
      category: s.category ?? "",
      location: s.location ?? "",
      competitors: (s.competitors ?? []).map((c) => ({ name: c.name, domain: c.domain ?? "" })),
      budget: Object.fromEntries(Object.entries(s.budget ?? {}).map(([k, v]) => [k, String(v)])),
      monitoring: { enabled: Boolean(s.monitoring?.enabled), interval_hours: String(s.monitoring?.interval_hours ?? 168), max_runs: s.monitoring?.max_runs ? String(s.monitoring.max_runs) : "" },
    });
  }, [data, form]);

  if (error) return <ErrorBox error={error} />;
  if (!data || !form) return <Loading />;
  const authorised = data.authorised_domains.length > 0;
  const host = hostOf(data.website_url);

  async function patch(body: Record<string, unknown>) {
    setBusy(true);
    setErr(null);
    setSaved(false);
    try {
      await send("PATCH", `/projects/${id}`, body);
      await mutate();
      setSaved(true);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  }

  function save(e: React.FormEvent) {
    e.preventDefault();
    if (!form) return;
    const budget: Record<string, number> = {};
    for (const [k, v] of Object.entries(form.budget)) if (v.trim() !== "") budget[k] = Number(v);
    patch({
      name: form.name,
      business_description: form.business_description,
      brand_name: form.brand_name,
      aliases: form.aliases.split(",").map((a) => a.trim()).filter(Boolean),
      category: form.category,
      location: form.location,
      competitors: form.competitors.filter((c) => c.name.trim()).map((c) => ({ name: c.name.trim(), domain: c.domain.trim() || null })),
      budget,
      monitoring: {
        enabled: form.monitoring.enabled,
        interval_hours: Number(form.monitoring.interval_hours || 168),
        ...(form.monitoring.max_runs ? { max_runs: Number(form.monitoring.max_runs) } : {}),
      },
    });
  }

  async function remove() {
    if (!window.confirm(`Delete the project “${data!.name}” and all of its runs, responses and experiments? This cannot be undone.`)) return;
    try {
      await send("DELETE", `/projects/${id}`);
      router.push("/");
    } catch (e) {
      setErr(e);
    }
  }

  const set = (patchObj: Partial<typeof form>) => setForm({ ...form, ...patchObj });

  return (
    <form onSubmit={save} className="grid max-w-3xl gap-4">
      <PageHeader title="Project settings" description={data.website_url} />
      <Card>
        <CardHeader>
          <CardTitle>Crawl authorisation</CardTitle>
          <CardDescription>CiteMind only crawls sites you own or are allowed to audit, and always follows robots.txt.</CardDescription>
        </CardHeader>
        <CardContent>
          <label className="flex items-center gap-3 text-sm">
            <Switch checked={authorised} disabled={busy} onCheckedChange={(v) => patch({ confirm_authorised: v })} aria-label="Authorised to crawl" />I own {host} or am authorised to crawl and audit it
          </label>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Business details</CardTitle>
          <CardDescription>Used to generate prompts and to detect your brand in answers. Only facts you enter or that are on your site are used in drafts.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2">
          <div className="grid gap-1">
            <Label htmlFor="name">Project name</Label>
            <Input id="name" value={form.name} onChange={(e) => set({ name: e.target.value })} maxLength={200} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="brand">Brand name</Label>
            <Input id="brand" value={form.brand_name} onChange={(e) => set({ brand_name: e.target.value })} maxLength={200} />
          </div>
          <div className="grid gap-1 md:col-span-2">
            <Label htmlFor="desc">Business description</Label>
            <Textarea id="desc" value={form.business_description} onChange={(e) => set({ business_description: e.target.value })} maxLength={5000} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="aliases">Other names (comma separated)</Label>
            <Input id="aliases" value={form.aliases} onChange={(e) => set({ aliases: e.target.value })} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="category">Category</Label>
            <Input id="category" value={form.category} onChange={(e) => set({ category: e.target.value })} maxLength={200} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="location">Location</Label>
            <Input id="location" value={form.location} onChange={(e) => set({ location: e.target.value })} maxLength={200} />
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Competitors</CardTitle>
          <CardDescription>Changes apply from the next run.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-2">
          {form.competitors.map((c, i) => (
            <div key={i} className="flex gap-2">
              <Input aria-label="Competitor name" placeholder="Name" value={c.name} onChange={(e) => set({ competitors: form.competitors.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })} />
              <Input aria-label="Competitor domain" placeholder="domain.com" value={c.domain} onChange={(e) => set({ competitors: form.competitors.map((x, j) => (j === i ? { ...x, domain: e.target.value } : x)) })} />
              <Button type="button" variant="ghost" size="sm" aria-label="Remove competitor" onClick={() => set({ competitors: form.competitors.filter((_, j) => j !== i) })}>
                <Trash2 />
              </Button>
            </div>
          ))}
          <div>
            <Button type="button" variant="outline" size="sm" disabled={form.competitors.length >= 20} onClick={() => set({ competitors: [...form.competitors, { name: "", domain: "" }] })}>
              <Plus /> Add competitor
            </Button>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Run limits</CardTitle>
          <CardDescription>Leave a field empty to use the server default (shown as the placeholder). A run stops before it would exceed any limit.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2">
          {BUDGET_FIELDS.map((f) => (
            <div key={f.key} className="grid gap-1">
              <Label htmlFor={f.key}>{f.label}</Label>
              <Input
                id={f.key}
                type="number"
                min={0}
                step={f.step ?? "1"}
                placeholder={defaults.data ? String(defaults.data.budget_defaults[f.key] ?? "") : ""}
                value={form.budget[f.key] ?? ""}
                onChange={(e) => set({ budget: { ...form.budget, [f.key]: e.target.value } })}
              />
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Scheduled monitoring</CardTitle>
          <CardDescription>Re-asks the benchmark prompts on a schedule to track visibility over time. Runs only when the worker process is running{defaults.data ? ` (this server runs in ${defaults.data.execution_mode} mode)` : ""}.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-3">
          <label className="flex items-center gap-3 text-sm md:col-span-3">
            <Switch checked={form.monitoring.enabled} onCheckedChange={(v) => set({ monitoring: { ...form.monitoring, enabled: v } })} aria-label="Enable monitoring" /> Enable scheduled monitoring
          </label>
          <div className="grid gap-1">
            <Label htmlFor="interval">Every (hours)</Label>
            <Input id="interval" type="number" min={6} value={form.monitoring.interval_hours} onChange={(e) => set({ monitoring: { ...form.monitoring, interval_hours: e.target.value } })} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="maxruns">Stop after (runs)</Label>
            <Input id="maxruns" type="number" min={1} placeholder={defaults.data ? String(defaults.data.loop_max_iterations) : ""} value={form.monitoring.max_runs} onChange={(e) => set({ monitoring: { ...form.monitoring, max_runs: e.target.value } })} />
          </div>
        </CardContent>
      </Card>
      {err ? <ErrorBox error={err} /> : null}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save settings"}
        </Button>
        {saved ? <span className="text-sm text-success">Saved</span> : null}
        <Button type="button" variant="danger" className="ml-auto" onClick={remove}>
          Delete project
        </Button>
      </div>
      <Note>Provider keys and server-wide limits are set in the server environment. See Settings in the top bar.</Note>
    </form>
  );
}
