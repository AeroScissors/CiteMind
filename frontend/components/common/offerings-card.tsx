"use client";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ErrorBox } from "@/components/ui/states";
import { send } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { OfferingsView } from "@/lib/types";

const SOURCE: Record<string, string> = {
  structured_data: "structured data on the page",
  offering_sentence: "a sentence where the site says what it offers",
  section_page: "a page in the site's offerings section",
  section_heading: "a heading on the site's offerings page",
  heading: "a heading that matches other evidence",
};

/** Onboarding step: the user confirms which proposed offerings are real and
 * can add their own. Benchmark questions are written from the confirmed list. */
export function OfferingsCard({ projectId }: { projectId: string }) {
  const { data, error, mutate } = useApi<OfferingsView>(`/projects/${projectId}/offerings`);
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [extra, setExtra] = useState("");
  const [custom, setCustom] = useState<string[]>([]);
  const [refresh, setRefresh] = useState(true);
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (!data) return;
    const confirmed = new Set(data.confirmed.map((x) => x.toLowerCase()));
    const init: Record<string, boolean> = {};
    for (const o of data.proposed) {
      init[o.name] = confirmed.size ? confirmed.has(o.name.toLowerCase()) : o.status !== "rejected" && o.confidence !== "low";
    }
    setPicked(init);
    const names = new Set(data.proposed.map((o) => o.name.toLowerCase()));
    setCustom(data.confirmed.filter((c) => !names.has(c.toLowerCase())));
  }, [data]);

  if (error) return <ErrorBox error={error} />;
  if (!data || data.brand_id === null) return null;

  async function save() {
    if (!data) return;
    setBusy(true);
    setSaveError(null);
    try {
      const confirmed = [...data.proposed.filter((o) => picked[o.name]).map((o) => o.name), ...custom];
      const rejected = data.proposed.filter((o) => !picked[o.name]).map((o) => o.name);
      const out = await send<OfferingsView>("PUT", `/projects/${projectId}/offerings`, {
        confirmed, rejected, refresh_questions: refresh,
      });
      setSaved(
        `Saved ${confirmed.length} offering${confirmed.length === 1 ? "" : "s"}.` +
          (out.questions_retired ? ` The next audit writes new questions (${out.questions_retired} retired).` : ""),
      );
      await mutate();
    } catch (e) {
      setSaveError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card role="region" aria-label="Confirm your offerings">
      <CardHeader>
        <CardTitle>What do you offer?</CardTitle>
        <CardDescription>{data.note}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {data.proposed.length === 0 ? (
          <p className="text-xs text-muted">
            Nothing on the crawled pages clearly names an offering. Add yours below so the benchmark questions match
            what you sell.
          </p>
        ) : (
          <ul className="grid gap-2">
            {data.proposed.map((o) => (
              <li key={o.name} className="flex items-start gap-2">
                <input
                  id={`off-${o.name}`}
                  type="checkbox"
                  className="mt-1"
                  checked={!!picked[o.name]}
                  onChange={(e) => setPicked({ ...picked, [o.name]: e.target.checked })}
                />
                <label htmlFor={`off-${o.name}`} className="grid gap-0.5">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{o.name}</span>
                    <Badge tone={o.confidence === "high" ? "success" : o.confidence === "medium" ? "accent" : "neutral"}>
                      {o.confidence} evidence
                    </Badge>
                  </span>
                  {o.evidence[0] ? (
                    <span className="text-xs text-muted">
                      From {SOURCE[o.evidence[0].source] ?? o.evidence[0].source}: “{o.evidence[0].quote.slice(0, 160)}”
                    </span>
                  ) : null}
                </label>
              </li>
            ))}
          </ul>
        )}
        {custom.length ? (
          <div className="flex flex-wrap gap-1.5">
            {custom.map((c) => (
              <Badge key={c} tone="accent">
                {c}{" "}
                <button type="button" aria-label={`Remove ${c}`} className="ml-1" onClick={() => setCustom(custom.filter((x) => x !== c))}>
                  ×
                </button>
              </Badge>
            ))}
          </div>
        ) : null}
        <form
          className="flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const v = extra.trim();
            if (v && !custom.some((c) => c.toLowerCase() === v.toLowerCase())) setCustom([...custom, v]);
            setExtra("");
          }}
        >
          <Input value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="Add an offering" className="w-56" aria-label="Add an offering" maxLength={80} />
          <Button type="submit" variant="outline" size="sm">Add</Button>
        </form>
        <label className="flex items-center gap-2 text-xs text-muted">
          <input type="checkbox" checked={refresh} onChange={(e) => setRefresh(e.target.checked)} />
          Write new benchmark questions from this list at the next audit (earlier runs then stop being directly comparable)
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm" onClick={save} disabled={busy}>
            {busy ? "Saving…" : "Confirm offerings"}
          </Button>
          <span className="text-xs text-muted">Questions now use: {data.questions_use.topics.slice(0, 5).join(", ") || "the category"} ({data.questions_use.basis})</span>
        </div>
        {saved ? <p className="text-xs text-success" role="status">{saved}</p> : null}
        {saveError ? <ErrorBox error={saveError} /> : null}
      </CardContent>
    </Card>
  );
}
