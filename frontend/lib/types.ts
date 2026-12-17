export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "budget_exceeded";

export interface Project {
  id: number;
  name: string;
  website_url: string;
  business_description: string;
  settings: {
    brand_name?: string;
    aliases?: string[];
    category?: string;
    location?: string;
    competitors?: { name: string; domain?: string | null }[];
    budget?: Record<string, number>;
    demo?: boolean;
    monitoring?: { enabled?: boolean; interval_hours?: number; max_runs?: number };
  };
  authorised_domains: string[];
  created_at: string;
  last_run?: Run | null;
  brands?: Brand[];
  run_count?: number;
}

export interface Step {
  name: string;
  agent: string;
  status: string;
  attempts: number;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  output: Record<string, unknown>;
  position: number;
}

export interface Run {
  id: number;
  project_id: number;
  kind: string;
  status: RunStatus;
  current_step: string | null;
  budget: Record<string, number>;
  usage: Record<string, number | boolean | string>;
  providers: string[];
  uses_mock: boolean;
  /** Where the run's stored answers came from (planned providers until answers exist). */
  answers_origin?: "simulated" | "model_only" | "observed" | "mixed" | "none" | null;
  error: string | null;
  experiment_id: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested: boolean;
  steps?: Step[];
}

export interface AgentEvent {
  id: number;
  run_id: number;
  step: string | null;
  agent: string | null;
  level: string;
  type: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface Metric {
  id: number;
  run_id: number;
  metric: string;
  provider: string | null;
  brand_id: number | null;
  value: number | null;
  numerator: number | null;
  denominator: number | null;
  ci_low: number | null;
  ci_high: number | null;
  is_mock: boolean;
  details: Record<string, unknown>;
}

export type Definitions = Record<string, { label: string; formula: string; notes?: string }>;

export interface Brand {
  id: number;
  name: string;
  aliases: string[];
  domain: string | null;
  is_own: boolean;
  source: string;
  confirmed: boolean;
  description: string;
  entities: Record<string, unknown>;
  visibility?: Metric | null;
  by_provider?: Record<string, Metric>;
}

export interface Finding {
  id: number;
  check_id: string;
  severity: string;
  category: string;
  title: string;
  detail: string;
  url: string | null;
  evidence: Record<string, unknown>;
}

export interface PageRow {
  id: number;
  url: string;
  final_url: string;
  status_code: number;
  depth: number;
  title: string | null;
  meta_description: string | null;
  canonical: string | null;
  lang: string | null;
  headings: { level: number; text: string }[];
  word_count: number;
  structured_data_types: string[];
  images_total: number;
  images_missing_alt: number;
  internal_links: number;
  external_links: number;
  rendered: boolean;
  injection_flags: string[];
  error: string | null;
}

export interface Prompt {
  id: number;
  text: string;
  intent: string;
  topic: string;
  source: string;
  is_active: boolean;
  is_benchmark: boolean;
  latest: null | { responses: number; mentioned: number; cited: number; mention_rate: number | null; run_id: number };
}

export interface Citation {
  id: number;
  response_id: number;
  url: string;
  normalized_url: string;
  domain: string;
  title: string | null;
  origin: string;
  classification: string;
  brand_id: number | null;
  claim_text: string | null;
  support_status: string;
  support_score: number | null;
  support_detail: string | null;
  /** verified | unsupported | broken | inaccessible | unchecked */
  verification_status?: string;
  http_status?: number | null;
  verification?: { status: string; reason: string; claim?: string; claim_kind?: string; missing?: string[]; final_url?: string } | null;
  start_index: number | null;
  end_index: number | null;
}

export interface Mention {
  brand_id: number;
  brand: string | null;
  is_own: boolean;
  count: number;
  list_rank: number | null;
  recommended: boolean;
  /** recommended | conditional | negative_comparison | descriptive */
  mention_class?: string;
  match?: { form?: string; kind?: string; reason?: string; evidence?: string[] } | null;
  first_position: number | null;
  contexts: string[];
}

export interface OfferingEvidence {
  url: string;
  quote: string;
  source: string;
}

export interface Offering {
  name: string;
  status: "proposed" | "confirmed" | "rejected";
  confidence: "high" | "medium" | "low";
  score: number;
  evidence: OfferingEvidence[];
}

export interface OfferingsView {
  brand_id: number | null;
  proposed: Offering[];
  confirmed: string[];
  rejected: string[];
  questions_use: { topics: string[]; basis: string };
  note: string;
  questions_retired?: number;
}

export interface Disclosure {
  origin: string;
  label: string;
  sentence: string;
  answers_by_origin: Record<string, number>;
  sources: { provider: string; model: string; origin: string; label: string; answers: number; rounds: number }[];
  warnings: string[];
}

export interface AIResponse {
  id: number;
  run_id: number;
  prompt_id: number;
  prompt: string | null;
  provider: string;
  model: string;
  model_version: string | null;
  result_source: string;
  is_mock: boolean;
  trial_index: number;
  text: string;
  search_queries: string[];
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  from_cache: boolean;
  error: string | null;
  injection_flags: string[];
  data_origin?: "observed" | "simulated" | "model_only";
  created_at: string;
  mentions: Mention[];
  citations: Citation[];
  raw?: unknown;
}

export interface Approval {
  id: number;
  recommendation_id: number | null;
  experiment_id: number | null;
  action: string;
  summary: string;
  payload: Record<string, unknown>;
  status: string;
  decided_by: string | null;
  decision_note: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface Recommendation {
  id: number;
  run_id: number;
  strategy_key: string;
  strategy_label: string;
  title: string;
  rationale: string;
  target_url: string | null;
  proposed_change: Record<string, unknown>;
  evidence: Record<string, unknown>;
  priority: number;
  status: string;
  verification: { passed?: boolean; checks?: { check: string; passed: boolean; detail: unknown; url?: string }[]; sources?: { url: string; text: string }[] };
  approval: Approval | null;
  experiment_id: number | null;
  created_at: string;
}

export interface ExperimentMetric {
  baseline: number | null;
  followup: number | null;
  baseline_n: number;
  followup_n: number;
  difference: number | null;
  z: number | null;
  p_value: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
  verdict?: string;
  warnings?: string[];
  common_prompts?: number;
}

export interface Experiment {
  id: number;
  hypothesis: string;
  strategy_key: string;
  recommendation_ids: number[];
  target_metric: string;
  baseline_run_id: number | null;
  followup_run_id: number | null;
  status: string;
  min_wait_days: number;
  implemented_at: string | null;
  evaluated_at: string | null;
  evaluate_after?: string;
  wait_passed?: boolean;
  result: {
    outcome?: string;
    caveats?: string[];
    metrics?: Record<string, ExperimentMetric>;
    evaluated_early?: boolean;
    implementation_note?: string | null;
    model_versions?: { baseline: string[]; followup: string[] };
  };
  created_at: string;
}

export interface MemoryRecord {
  id: number;
  kind: string;
  strategy_key: string | null;
  content: string;
  data: Record<string, unknown>;
  run_id: number | null;
  experiment_id: number | null;
  created_at: string;
  similarity: number | null;
}

export interface Strategy {
  key: string;
  label: string;
  successes: number;
  failures: number;
  inconclusive: number;
  posterior_mean: number;
  evidence_is_mock: boolean;
  updated_at: string | null;
}

export interface ProviderStatus {
  id: string;
  label: string;
  model: string;
  configured: boolean;
  is_mock: boolean;
  result_source: string;
  reason: string | null;
  docs_url: string;
  key_env: string | null;
  enabled: boolean;
  usable: boolean;
}

export interface GroundingCheck {
  check: string;
  passed: boolean;
  detail: string;
}

export interface Analysis {
  id: number;
  run_id: number;
  kind: string;
  provider: string;
  model: string;
  is_mock: boolean;
  status: "ok" | "needs_review" | "failed" | "skipped";
  content: Record<string, unknown>;
  checks: GroundingCheck[];
  error: string | null;
  cached: boolean;
  data_origin: "model_analysis" | "model_analysis_mock";
  created_at: string;
}

export interface LLMCallRow {
  id: number;
  run_id: number | null;
  task: string;
  provider: string;
  model: string;
  status: string;
  attempts: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  reasoning_tokens: number | null;
  total_tokens: number | null;
  latency_ms: number | null;
  finish_reason: string | null;
  error: string | null;
  created_at: string;
}

export interface LLMStatus {
  active: "nvidia" | "mock" | "none";
  provider_setting: string;
  nvidia_key_set: boolean;
  model: string;
  model_known: boolean;
  model_status: string;
  base_url: string;
  json_mode: string;
  thinking: boolean;
  max_output_tokens: number;
  max_concurrency: number;
  requests_per_minute: number;
  cache_ttl_hours: number;
  reason: string | null;
  docs_url: string;
}
