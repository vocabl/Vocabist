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
};

export type ModelInfo = {
  key: string; provider: string; model_id: string; display_name: string; capabilities: string[];
  enabled: boolean; status: string; status_reason?: string; last_success?: string | null;
  failure_count?: number; last_latency_ms?: number | null;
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

export type RouteInfo = { task: string; required_capability: string; chain: string[]; enabled: boolean; is_override: boolean;
  invalid_models: string[] };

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
