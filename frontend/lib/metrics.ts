import type { Metric } from "./types";

export const HEADLINE = ["brand_mention_rate", "citation_rate", "recommendation_rate", "share_of_voice"];
export const SECONDARY = ["citation_accuracy", "brand_info_accuracy", "content_coverage", "api_cost"];

export function overall(metrics: Metric[], name: string): Metric | undefined {
  return metrics.find((m) => m.metric === name && m.provider === null && (name !== "competitor_visibility" || m.brand_id !== null));
}

export function byProvider(metrics: Metric[], name: string): Metric[] {
  return metrics.filter((m) => m.metric === name && m.provider !== null);
}
