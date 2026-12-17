"use client";
import { Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Note, PageHeader } from "@/components/common/notices";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { ErrorBox } from "@/components/ui/states";
import { send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { Project, ProviderStatus } from "@/lib/types";

interface Comp {
  name: string;
  domain: string;
}

export default function Onboarding() {
  const router = useRouter();
  const providers = useApi<{ active: string[]; providers: ProviderStatus[] }>("/providers");
  const [url, setUrl] = useState("");
  const [brand, setBrand] = useState("");
  const [desc, setDesc] = useState("");
  const [category, setCategory] = useState("");
  const [location, setLocation] = useState("");
  const [comps, setComps] = useState<Comp[]>([{ name: "", domain: "" }]);
  const [authorised, setAuthorised] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const active = providers.data?.providers.filter((p) => p.enabled) ?? [];
  const onlyMock = active.length > 0 && active.every((p) => p.is_mock);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const p = await send<Project & { run?: { id: number } }>("POST", "/projects", {
        website_url: url.trim(),
        brand_name: brand.trim() || null,
        business_description: desc,
        category: category.trim() || null,
        location: location.trim() || null,
        competitors: comps.filter((c) => c.name.trim()).map((c) => ({ name: c.name.trim(), domain: c.domain.trim() || null })),
        confirm_authorised: authorised,
        start_audit: authorised,
      });
      router.push(p.run ? `/projects/${p.id}/runs/${p.run.id}` : `/projects/${p.id}`);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-3xl p-6">
      <PageHeader title="New project" description="Tell CiteMind about the website. Everything except the address is optional; CiteMind fills gaps from the site itself and shows where each fact came from." />
      <form onSubmit={submit} className="grid gap-4">
        <Card>
          <CardHeader>
            <CardTitle>Website</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3">
            <div className="grid gap-1">
              <Label htmlFor="url">Website address</Label>
              <Input id="url" required placeholder="https://www.example.com" value={url} onChange={(e) => setUrl(e.target.value)} />
            </div>
            <div className="grid gap-1">
              <Label htmlFor="desc">What the business does</Label>
              <Textarea id="desc" placeholder="A short description in your own words" value={desc} onChange={(e) => setDesc(e.target.value)} />
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="grid gap-1">
                <Label htmlFor="brand">Brand name</Label>
                <Input id="brand" placeholder="Detected from the site if blank" value={brand} onChange={(e) => setBrand(e.target.value)} />
              </div>
              <div className="grid gap-1">
                <Label htmlFor="cat">Category</Label>
                <Input id="cat" placeholder="e.g. bike repair shop" value={category} onChange={(e) => setCategory(e.target.value)} />
              </div>
              <div className="grid gap-1">
                <Label htmlFor="loc">Main location</Label>
                <Input id="loc" placeholder="Optional" value={location} onChange={(e) => setLocation(e.target.value)} />
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Competitors</CardTitle>
            <CardDescription>Optional. CiteMind also suggests competitors it finds in AI answers; you confirm them before they count.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-2">
            {comps.map((c, i) => (
              <div key={i} className="flex gap-2">
                <Input aria-label={`Competitor ${i + 1} name`} placeholder="Name" value={c.name} onChange={(e) => setComps(comps.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
                <Input aria-label={`Competitor ${i + 1} domain`} placeholder="Domain (optional)" value={c.domain} onChange={(e) => setComps(comps.map((x, j) => (j === i ? { ...x, domain: e.target.value } : x)))} />
                <Button type="button" variant="ghost" size="icon" aria-label="Remove competitor" onClick={() => setComps(comps.filter((_, j) => j !== i))}>
                  <Trash2 />
                </Button>
              </div>
            ))}
            <div>
              <Button type="button" variant="outline" size="sm" onClick={() => setComps([...comps, { name: "", domain: "" }])} disabled={comps.length >= 20}>
                <Plus /> Add competitor
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="grid gap-3 pt-4">
            <label className="flex items-start gap-3 text-sm">
              <input type="checkbox" className="mt-1 size-4 accent-[var(--accent)]" checked={authorised} onChange={(e) => setAuthorised(e.target.checked)} />
              <span>
                I own this website or am authorised to crawl it. CiteMind reads public pages only, follows robots.txt and its crawl limits,
                and never changes the site.
              </span>
            </label>
            {onlyMock ? (
              <Note>
                No AI provider keys are configured, so the first audit will use the <strong>mock provider</strong>. Its answers are generated
                for development and are clearly labelled; they are not real AI search results.
              </Note>
            ) : null}
            {active.length > 0 && !onlyMock ? (
              <Note>The audit will query: {active.map((p) => p.label).join(", ")}. Each run stays within the budget limits in settings.</Note>
            ) : null}
            {error ? <ErrorBox error={error} /> : null}
            <div className="flex justify-end gap-2">
              <Button type="submit" disabled={busy || !url.trim()}>
                {authorised ? "Create project and start audit" : "Create project"}
              </Button>
            </div>
          </CardContent>
        </Card>
      </form>
    </main>
  );
}
