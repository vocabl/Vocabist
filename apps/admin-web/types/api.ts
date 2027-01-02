// Response shapes of the existing backend admin API (backend/admin_routes.py), as used here.
// Only fields this site reads are typed; anything else is passed through untouched.

export type Gate = { ready: boolean; blocking: { code: string; message: string }[]; warnings: { code: string; message: string }[] };

export type UsageAgg = {
  requests_total: number; requests_today: number; requests_week: number;
  success: number; failure: number; fallback_events: number;
  success_rate: number; failure_rate: number; fallback_rate: number;
  avg_latency_ms: number | null;
  by_model: Record<string, number>; by_task: Record<string, number>; by_provider: Record<string, number>;
  total_tokens: number | null; token_info: string; estimated_cost: string;
  // Phase 2 additions (optional: an older backend does not send them)
  rate_limit_events?: number; retries_total?: number;
  tokens?: { reported: { prompt: number; completion: number; total: number; calls: number };
    estimated: { total: number; calls: number }; estimated_call_share_pct: number; note: string };
  by_model_detail?: Record<string, UsageBucket>;
  pricing?: { billing_model: string; priced_models: string[]; actual_billed_cost: string; estimated_cost: string };
};

export type UsageBucket = {
  calls: number; success: number; failed: number; fallback_calls: number; retries: number; rate_limit_events: number;
  prompt_tokens_reported: number; completion_tokens_reported: number; total_tokens_reported: number;
  tokens_estimated: number; calls_estimated: number; avg_latency_ms: number | null; success_rate: number; last_ts: string | null;
};

export type Lifecycle = 'active' | 'inactive' | 'experimental' | 'retired';

export type BenchmarkHeadline = { metric: string; value: number | null; scale: string; basis: string };

export type ModelInfo = {
  settings_version?: number;
  protected?: boolean;
  key: string; provider: string; model_id: string; display_name: string; capabilities: string[];
  enabled: boolean; status: string; status_reason?: string; last_success?: string | null;
  failure_count?: number; last_latency_ms?: number | null;
  // Phase 2 registry metadata (optional: an older backend does not send it)
  lifecycle?: Lifecycle; family?: string; notes?: string; timeout_s?: number; routable?: boolean;
  routing_blockers?: string[]; embedding_dims?: number | null; endpoint_type?: string;
  benchmark_score?: BenchmarkHeadline | null; benchmark_date?: string | null;
  latency_ms?: { calls: number; median: number | null; p95: number | null } | null;
  reliability?: { http_calls?: number; http_ok?: number; valid_output?: number; valid_output_of?: number } | null;
};

export type AiEndpoint = { purpose: string; host: string };
export type AiProviderGroup = {
  provider: string; configured: boolean; status: string; capabilities: string[]; endpoints: AiEndpoint[];
  last_health_check: string | null; models_active: number; models_experimental: number; models_retired: number;
  models: ModelInfo[];
};

export type AiHealth = {
  breaker: { enabled: boolean; threshold: number; cooldown_s: number };
  models: { model: string; display_name: string; status: string; lifecycle: Lifecycle; last_success: string | null;
    last_latency_ms: number | null; failure_count: number;
    circuit: { state: 'closed' | 'open' | 'half_open'; consecutive_failures: number; retry_in_s?: number | null } }[];
};

export type AiBudget = { task: string; daily_limit: number | null; used_today: number; remaining: number | null;
  exhausted: boolean; source: string | null; reserved_now?: number; open_reservations?: number; version?: number;
  editable?: boolean };

export type AiBenchmarkModel = {
  label?: string; kind?: string; availability?: { status: string | null; http: number | null };
  headline?: BenchmarkHeadline | null; latency_ms?: { calls: number; median: number | null; p95: number | null };
  vocabulary?: { stage: string; samples: number | null; score: number | null; new_unique: number | null; expected: number | null };
};
export type AiBenchmark = {
  run: { main_run: { id: string; url: string; date: string; calls: number | null; commit: string } | null;
    closure_run?: { id?: string; url?: string; date?: string } | null; notes: string[] };
  models: Record<string, AiBenchmarkModel>;
  registry_keys: Record<string, string>;
};

export type Dashboard = {
  vocabulary: { total: number; published: number; review: number; draft: number; archived: number; ai_generated: number };
  ai: UsageAgg;
  providers: ModelInfo[];
  jobs: { total: number; running: number; completed: number; partial: number; failed: number };
  nvidia_configured: boolean;
};

export type Quality = { blocking: string[]; warnings: string[] };

export type Word = {
  id: string; headword: string; status?: string; provenance?: string; cefr?: string | null; part_of_speech?: string | null;
  simple_definition?: string | null; easy_meaning?: string | null; detailed_definition?: string | null;
  example?: string | null; easy_example?: string | null; contextual_examples?: string[] | null;
  phonetic?: string | null; phonetic_us?: string | null; phonetic_uk?: string | null;
  synonyms?: string[] | null; antonyms?: string[] | null; collocations?: string[] | null;
  common_mistakes?: string | null; usage_notes?: string | null; register?: string | null; topic?: string | null;
  entry_type?: string | null; human_reviewed?: boolean | null; quality?: Quality;
  audio?: { us_url?: string | null; uk_url?: string | null; url?: string | null; tts_url?: string | null } | null;
  updated_at?: string | null; created_at?: string | null;
};

export type WordList = { total: number; words: Word[]; scanned?: number; scan_complete?: boolean };
export type WordDetail = { word: Word; validation: unknown; readiness: Gate };
export type AuditEntry = { id: number | string; action: string; actor: string; from_status?: string | null; to_status?: string | null;
  reason?: string | null; created_at?: string | null };

export type AdminScenario = {
  id: string; title: string; category: string; category_label?: string; level: string; objective: string; questions?: number;
  status: string; provenance: string; reviewed_by?: string | null; reviewed_at?: string | null; quality: Quality;
};

export type AdminComparison = {
  id: string; title: string; level: string; headwords: string[]; summary: string; status: string; provenance: string;
  reviewed_by?: string | null; reviewed_at?: string | null; quality: Quality;
};

export type DialogueLine = { speaker: string; text: string };
export type Question = { type?: string; prompt: string; options: string[]; answer: number; explanation?: string };

export type Scenario = {
  id: string; title: string; category: string; level: string; objective: string; context: string;
  dialogue: DialogueLine[]; questions: Question[]; vocabulary: { headword: string; note: string }[];
  key_expressions: string[]; regional_notes: { variant: string; note: string }[];
  writing_task?: { prompt: string } | null; response_tasks?: { turn: string; prompt: string; target: string; model_answer: string }[];
  status: string; provenance: string; reviewed_by?: string | null; reviewed_at?: string | null;
};

export type ComparisonItem = { headword: string; part_of_speech?: string; meaning: string; use?: string; grammar?: string;
  example?: string; examples?: string[] };

export type Comparison = {
  id: string; title: string; level: string; headwords: string[]; summary: string; items: ComparisonItem[];
  typical_errors: { wrong: string; right: string }[]; questions: Question[]; regional_notes: { variant: string; note: string }[];
  status: string; provenance: string; reviewed_by?: string | null; reviewed_at?: string | null;
};

export type ProviderItem = { id: string; label: string; configured: boolean; missing: string[]; requirements: string[];
  affects: string[]; without_it: string };
export type ProviderReadiness = { providers: ProviderItem[]; summary: { configured: number; total: number }; note: string };

export type Health = {
  checked_at: string; admin_api_reachable: boolean;
  liveness: { reachable: boolean; ok: boolean; latency_ms: number | null };
  readiness: { reachable: boolean; ok: boolean; latency_ms: number | null; database: boolean | null; nvidia_configured: boolean | null };
};

export type Insights = {
  period_days: number; total_requests: number; total_successful: number; total_failed: number; total_fallback: number;
  overall_success_rate: number; overall_avg_latency_ms: number | null;
  models: { model: string; provider: string; requests: number; successful: number; failed: number; success_rate: number;
    avg_latency_ms: number | null }[];
  tasks: Record<string, unknown> | unknown[];
};

export type ChainEntry = { key: string; role: 'primary' | 'fallback'; model_id: string | null; display_name: string | null;
  provider: string | null; timeout_s: number | null; lifecycle: Lifecycle | null; fallback_eligible: boolean };
export type TaskPolicy = { retries: number | null; backoff_base_s: number | null; backoff_max_s: number; jitter: number;
  output_validation: string; fallback: boolean; rate_limit_policy: string; usage_policy: string; note: string };
export type RouteInfo = {
  version?: number; updated_by?: string | null; updated_at?: string | null; task: string; required_capability: string; chain: string[]; enabled: boolean; is_override: boolean;
  invalid_models: string[]; chain_detail?: ChainEntry[]; default_chain?: string[]; policy?: TaskPolicy };

export type EntitlementHistory = {
  user_id: string; tier: string | null; pro_until: string | null;
  grants: { id?: string | number; days?: number; reason?: string; created_at?: string; granted_by?: string; revoked_at?: string | null;
    pro_until?: string | null; [k: string]: unknown }[];
  audit: { id?: string | number; action?: string; actor?: string; reason?: string; created_at?: string; [k: string]: unknown }[];
};

export type LibraryKind = 'scenarios' | 'comparisons';
export type LibraryPreview = {
  kind: LibraryKind; version: string; total: number; library_total: number; offset: number; limit: number; has_more: boolean;
  by_status: Record<string, number>; by_category: Record<string, number>; category_names: Record<string, string>;
  by_level: Record<string, number>;
  items: { id: string; title: string; level: string; category: string; category_name: string; status: string; review_state: string;
    needs_migration: boolean; problems: string[] }[];
};

export type MonitorRow = {
  model: string; display_name: string; provider: string; model_id: string; lifecycle: Lifecycle;
  monitoring_enabled: boolean; interval_s: number; status: string; status_since: string | null;
  last_checked: string | null; last_success: string | null; last_failure: string | null; latency_ms: number | null;
  http_status: number | null; consecutive_failures: number; error_category: string | null; error: string;
  method: string | null; checks_total: number; paused_reason: string | null; next_check_in_s: number | null; checking: boolean;
};

export type MonitorOverview = {
  settings: { enabled: boolean; default_interval_s: number; intervals: number[]; max_fast_models: number };
  scheduler: { requested_by_environment: boolean; running: boolean; lock_held: boolean; started_at: string | null; in_flight: string[]; scope: string;
    policy?: 'on' | 'off' | 'admin'; enabled?: boolean; active?: boolean; explanation?: string;
    leader?: { holder: string | null; expires_at: string | null; is_this_instance: boolean } | null };
  statuses: string[]; retention: { days: number; keep_per_model: number };
  token_budget: { task: string; default_daily_tokens: number }; models: MonitorRow[];
};

export type MonitorHistoryItem = {
  ts: string; model: string; provider: string; status: string | null; ok: boolean | null; latency_ms?: number | null;
  http_status?: number | null; error_category?: string | null; error?: string; consecutive_failures?: number;
  method: string; tokens_total: number; tokens_estimated?: boolean; source: string; skipped?: string;
};
