import { contentV2Query, type ContentV2Kind, type ContentV2Query } from '@/src/utils/adminContentV2';
import { useQuery } from '@tanstack/react-query';
import { api as rawApi, ApiError } from '@/src/api/client';
import { adminRefusalMessage, canSee } from '@/src/utils/adminAccess';
import type { BudgetRow, Diagnosis } from '@/src/utils/aiAdmin';
import { reviewQuery, type ContentBatch, type ReviewFilters } from '@/src/utils/adminReview';
import { useAuth } from '@/src/auth/AuthContext';
import type { PrereviewKind, PrereviewResult, PrereviewSummary } from '@/src/utils/prereview';

export { adminRefusalMessage };

export type ProviderItem = {
  id: string; label: string; configured: boolean; missing: string[]; requirements: string[];
  affects: string[]; without_it: string;
};
export type ProviderReadiness = { providers: ProviderItem[]; summary: { configured: number; total: number }; note: string };

// ── Types ───────────────────────────────────────────────
/** GET /admin/me (Admin 2.0): identity plus the roles and permissions the backend enforces. */
export type AdminMe = {
  is_admin: boolean;
  email: string;
  user_id?: string;
  roles?: string[];
  permissions?: string[];
  step_up_permissions?: string[];
  admin_session_active?: boolean;
  session_expires_at?: string | null;
  configuration_problems?: string[];
};

/** Admin calls: the same client, with the refusal codes turned into clear messages. */
async function api<T = any>(path: string, opts?: Parameters<typeof rawApi>[1]): Promise<T> {
  try {
    return await rawApi<T>(path, opts);
  } catch (e) {
    if (e instanceof ApiError && e.detail && typeof e.detail === 'object') {
      const code = (e.detail as { code?: unknown }).code;
      const msg = adminRefusalMessage(code, e.message);
      if (msg !== e.message) throw new ApiError(e.status, msg, e.network, e.code, e.detail);
    }
    throw e;
  }
}

export type ModelInfo = {
  key: string;
  provider: string;
  model_id: string;
  display_name: string;
  capabilities: string[];
  modality: string;
  enabled: boolean;
  status: string;
  status_reason?: string;
  default_temperature?: number | null;
  context?: string | null;
  notes?: string;
  last_success?: string | null;
  failure_count?: number;
  last_latency_ms?: number | null;
  // Phase 2 registry metadata (optional: an older backend does not send it)
  retired?: string | null;
  lifecycle?: 'active' | 'inactive' | 'experimental' | 'retired';
  family?: string;
  timeout_s?: number;
  routable?: boolean;
  routing_blockers?: string[];
  embedding_dims?: number | null;
  benchmark_score?: { metric: string; value: number | null; scale: string; basis: string } | null;
  benchmark_date?: string | null;
  latency_ms?: { calls: number; median: number | null; p95: number | null } | null;
  reliability?: { http_calls?: number; http_ok?: number; valid_output?: number; valid_output_of?: number } | null;
  // diagnostics (optional: an older backend does not send them)
  last_error?: string; runtime_status?: string; settings_version?: number; diagnosis?: Diagnosis;
};

export type ProviderGroup = {
  provider: string; configured: boolean; models: ModelInfo[];
  status?: string; capabilities?: string[]; endpoints?: { purpose: string; host: string }[];
  last_health_check?: string | null; models_active?: number; models_experimental?: number; models_retired?: number;
};

export type MonitorRow = {
  model: string; display_name: string; provider: string; lifecycle: string; monitoring_enabled: boolean; interval_s: number;
  status: string; last_checked: string | null; last_success: string | null; latency_ms: number | null;
  consecutive_failures: number; error_category: string | null; error: string; paused_reason: string | null; checking: boolean;
  status_since?: string | null; last_failure?: string | null; http_status?: number | null; checks_total?: number;
  next_check_in_s?: number | null;
};
export type SchedulerView = {
  running: boolean; requested_by_environment: boolean; scope: string;
  policy?: 'on' | 'off' | 'admin'; enabled?: boolean; active?: boolean; loop_running?: boolean; lock_held?: boolean;
  refused_reason?: string | null; this_instance?: string; explanation?: string;
  leader?: { holder: string | null; expires_at: string | null; is_this_instance: boolean } | null;
};
export type MonitorOverview = {
  settings: { enabled: boolean; default_interval_s: number; intervals: number[]; max_fast_models: number;
    scheduler_enabled?: boolean; scheduler_policy?: 'on' | 'off' | 'admin' };
  scheduler: SchedulerView;
  retention: { days: number; keep_per_model: number }; token_budget: { default_daily_tokens: number }; models: MonitorRow[];
};

export type AiHealth = {
  breaker: { enabled: boolean; threshold: number; cooldown_s: number };
  models: { model: string; display_name: string; status: string; lifecycle: string; last_success: string | null;
    last_latency_ms: number | null; failure_count: number;
    circuit: { state: 'closed' | 'open' | 'half_open'; consecutive_failures: number; retry_in_s?: number | null } }[];
};

export type AiBudget = BudgetRow & { day?: string | null };
export type AiBudgets = { budgets: AiBudget[]; note: string; scope?: string; shared?: boolean; resets_at?: string; day?: string };

export type AiBenchmark = {
  run: { main_run: { id: string; url: string; date: string; calls: number | null; commit: string } | null; notes: string[] };
  models: Record<string, { label?: string; kind?: string; availability?: { status: string | null; http: number | null };
    headline?: { metric: string; value: number | null; scale: string; basis: string } | null;
    latency_ms?: { calls: number; median: number | null; p95: number | null } }>;
};

export type Dashboard = {
  vocabulary: { total: number; published: number; review: number; draft: number; archived: number; ai_generated: number };
  ai: UsageAgg;
  providers: ModelInfo[];
  jobs: { total: number; running: number; completed: number; partial: number; failed: number };
  nvidia_configured: boolean;
};

export type UsageAgg = {
  requests_total: number; requests_today: number; requests_week: number;
  success: number; failure: number; fallback_events: number;
  success_rate: number; failure_rate: number; fallback_rate: number;
  avg_latency_ms: number | null;
  by_model: Record<string, number>; by_task: Record<string, number>; by_provider: Record<string, number>;
  total_tokens: number | null; token_info: string; estimated_cost: string;
  // Phase 2 additions (optional)
  rate_limit_events?: number; retries_total?: number;
  tokens?: { reported: { prompt: number; completion: number; total: number; calls: number };
    estimated: { total: number; calls: number }; estimated_call_share_pct: number; note: string };
  by_model_detail?: Record<string, { calls: number; success: number; failed: number; fallback_calls: number; retries: number;
    rate_limit_events: number; total_tokens_reported: number; tokens_estimated: number; avg_latency_ms: number | null; success_rate: number }>;
  pricing?: { billing_model: string; priced_models: string[]; actual_billed_cost: string; estimated_cost: string };
};

export type RouteInfo = {
  task: string; required_capability: string; chain: string[];
  version?: number; updated_by?: string | null; updated_at?: string | null;
  enabled: boolean; is_override: boolean; invalid_models: string[];
  retired_models?: string[]; unusable_models?: string[]; warnings?: string[];
  chain_detail?: { key: string; role: 'primary' | 'fallback'; model_id: string | null; display_name: string | null;
    timeout_s: number | null; lifecycle: string | null }[];
  default_chain?: string[];
  policy?: { retries: number | null; backoff_max_s: number; fallback: boolean; output_validation: string };
};

export type Job = {
  id: string; task: string; status: string; params: any;
  /** valid_count = NEW, VALID, UNIQUE words saved (the target counter). */
  requested_count: number; generated_count: number; valid_count: number;
  invalid_count: number; duplicate_count: number; model?: string; provider?: string;
  fallback_used?: boolean; word_ids: string[]; error?: string | null;
  created_at: string; started_at?: string | null; completed_at?: string | null; log?: string[];
  // Present on jobs created after the generation fix; older records may lack them.
  remaining?: number; batches?: number; failed_batches?: number; fallback_batches?: number;
  duplicate_breakdown?: { existing: number; in_job: number; inflection: number; variant?: number };
  surplus_count?: number; models_used?: Record<string, number>;
  tokens?: { prompt: number; completion: number; total: number };
  progress?: { done: number; total: number; percent: number; label: string };
  stop_reason?: string | null; stop_detail?: string | null; last_error?: string | null;
  resumable?: boolean; resume_count?: number; updated_at?: string | null;
  // Durable store, retries and full token accounting (failed fallback calls included).
  retry_count?: number; retry_waits_s?: number[];
  model_calls?: Record<string, { calls: number; failures: number; tokens: number }>;
  estimated_cost?: number | null; budgets?: { tokens?: number | null; cost?: number | null };
  recoveries?: number; has_worker?: boolean; lease_expired?: boolean;
};

export type JobStoreInfo = { kind: 'database' | 'file' | null; durable: boolean; note: string };

export type AdminScenario = {
  id: string; title: string; category: string; category_label: string; level: string; objective: string; questions: number;
  status: string; provenance: string; reviewed_by?: string | null; reviewed_at?: string | null;
  quality: { blocking: string[]; warnings: string[] };
};

export type AdminComparison = {
  id: string; title: string; level: string; headwords: string[]; summary: string; status: string; provenance: string;
  reviewed_by?: string | null; reviewed_at?: string | null; quality: { blocking: string[]; warnings: string[] };
};

export type AuditRow = { id: number; action: string; actor: string; from_status?: string | null; to_status?: string | null;
  reason?: string | null; created_at?: string; details?: Record<string, unknown> | null };

export type ReviewWord = {
  id: string; headword: string; cefr?: string; part_of_speech?: string;
  simple_definition?: string; example?: string; synonyms?: string[]; antonyms?: string[];
  word_family?: string[]; mnemonic?: string; common_mistakes?: string;
  provenance?: string; status?: string; content_collection?: string | null; entry_type?: string | null;
  phonetic_us?: string | null; phonetic_uk?: string | null; topic?: string | null;
  collocations?: string[]; grammar_patterns?: string[]; register?: string | null; domains?: string[];
  /** Automated quality summary from the review list (codes only). */
  quality?: { blocking: string[]; warnings: string[] };
};

// ── API calls ───────────────────────────────────────────
export const adminApi = {
  me: () => api<AdminMe>('/admin/me'),
  dashboard: () => api<Dashboard>('/admin/dashboard'),
  providers: () => api<{ providers: ProviderGroup[] }>('/admin/ai/providers'),
  models: () => api<{ models: ModelInfo[] }>('/admin/ai/models'),
  toggleModel: (key: string, enabled: boolean) =>
    api<ModelInfo>(`/admin/ai/models/${key}/toggle`, { method: 'POST', body: { enabled } }),
  pingModel: (key: string) =>
    api<{ model: string; status: string; latency_ms?: number; error?: string; http_status?: number | null; method?: string;
      detail?: string; reason?: string; recommendation?: string | null; dims?: number | null; compatible_with_store?: boolean;
      note?: string }>(`/admin/ai/models/${key}/ping`, { method: 'POST' }),
  routing: () => api<{ routing: RouteInfo[]; tasks: string[] }>('/admin/ai/routing'),
  /** chain [] with enabled=false removes the override (the task goes back to its default chain). */
  /** expectedVersion: the version the admin saw; the server answers 409 if someone changed it meanwhile. */
  setRouting: (task: string, chain: string[], enabled = true, expectedVersion?: number) =>
    api<{ routing: RouteInfo[] }>('/admin/ai/routing', {
      method: 'PUT', body: { task, chain, enabled, ...(expectedVersion === undefined ? {} : { expected_version: expectedVersion }) } }),
  benchmark: () => api<AiBenchmark>('/admin/ai/benchmark'),
  aiHealth: () => api<AiHealth>('/admin/ai/health'),
  monitor: () => api<MonitorOverview>('/admin/ai/monitor'),
  monitorCheck: (model: string) => api<{ status: string }>(`/admin/ai/monitor/${encodeURIComponent(model)}/check`, { method: 'POST', body: {} }),
  monitorSetModel: (model: string, patch: { enabled?: boolean; interval_s?: number }) =>
    api<MonitorOverview>(`/admin/ai/monitor/${encodeURIComponent(model)}`, { method: 'PUT', body: patch }),
  monitorSetGlobal: (patch: { enabled?: boolean; default_interval_s?: number; scheduler_enabled?: boolean }) =>
    api<MonitorOverview>('/admin/ai/monitor/settings', { method: 'PUT', body: patch }),
  budgets: () => api<AiBudgets>('/admin/ai/budgets'),
  /** expectedVersion: the version the screen showed (0 = no saved budget yet); a newer database version is a 409. */
  setBudget: (task: string, daily_tokens: number, expectedVersion?: number) =>
    api<AiBudgets>('/admin/ai/budgets', {
      method: 'PUT', body: { task, daily_tokens, enabled: true,
        ...(expectedVersion === undefined ? {} : { expected_version: expectedVersion }) } }),
  usage: () => api<UsageAgg>('/admin/ai/usage'),
  jobs: () => api<{ jobs: Job[]; job_store?: JobStoreInfo; legacy_pending?: number }>('/admin/ai/jobs'),
  /** Copy this server's legacy job files into the database store (dry run unless dryRun=false). */
  importLegacyJobs: (dryRun: boolean) =>
    api<{ dry_run: boolean; files: number; would_import: number; imported: number; already_present: number;
      unreadable: number; failed: number }>('/admin/ai/jobs/import-legacy', { method: 'POST', body: { dry_run: dryRun } }),
  job: (id: string) => api<Job>(`/admin/ai/jobs/${id}`),
  createJob: (body: any) => api<Job>('/admin/ai/jobs', { method: 'POST', body }),
  cancelJob: (id: string) => api<Job>(`/admin/ai/jobs/${id}/cancel`, { method: 'POST' }),
  /** Continue a PARTIAL/FAILED job for its remaining words (same id and settings). */
  resumeJob: (id: string) => api<Job>(`/admin/ai/jobs/${id}/resume`, { method: 'POST' }),
  reviewQueue: (f: string | ReviewFilters = '', offset = 0, signal?: AbortSignal) =>
    api<{ total: number; words: ReviewWord[]; scanned?: number; scan_complete?: boolean }>(
      `/admin/vocabulary/review?${reviewQuery(typeof f === 'string' ? { search: f } : f, undefined, offset)}`, { signal }),
  /** Audit history of one word (newest first, at most 50 rows). */
  wordAudit: (id: string) => api<{ word_id: string; available: boolean; entries: AuditRow[] }>(`/admin/vocabulary/${encodeURIComponent(id)}/audit`),
  /** ARCHIVED -> REVIEW with a reason (audited); the word then needs a fresh review. */
  reopen: (id: string, reason: string) => api(`/admin/vocabulary/${encodeURIComponent(id)}/reopen`, { method: 'POST', body: { reason } }),
  /** Edit content fields (server allows only EDITABLE_WORD_FIELDS); audited. */
  editWord: (id: string, changes: Partial<ReviewWord>) =>
    api<{ word: ReviewWord; changed: string[] }>(`/admin/vocabulary/${id}`, { method: 'PATCH', body: changes }),
  /** `reviewed: true` records that a person checked AI-generated content; the gate still applies. */
  publishReviewed: (id: string, reviewed: boolean) =>
    api(`/admin/vocabulary/${id}/publish`, { method: 'POST', body: { reviewed } }),
  // Scenarios (migration 022): same review lifecycle as articles
  scenarios: () => api<{ scenarios: AdminScenario[]; total: number }>('/admin/scenarios'),
  scenario: (id: string) => api<{ scenario: any; readiness: { ready: boolean; blocking: { code: string; message: string }[];
    warnings: { code: string; message: string }[] } }>(`/admin/scenarios/${id}`),
  importScenarios: () => api<{ added: string[]; skipped: string[] }>('/admin/scenarios/import-curated', { method: 'POST' }),
  publishScenario: (id: string, reviewed: boolean) => api(`/admin/scenarios/${id}/publish`, { method: 'POST', body: { reviewed } }),
  archiveScenario: (id: string) => api(`/admin/scenarios/${id}/archive`, { method: 'POST', body: {} }),
  archiveScenarioWithReason: (id: string, reason: string) =>
    api(`/admin/scenarios/${id}/archive`, { method: 'POST', body: { reason } }),
  // Phrasal verbs / idioms / expressions (words) and comparisons (migration 023)
  importExpressions: () => api<{ created: string[]; exists: string[]; rejected: string[] }>(
    '/admin/vocabulary/import-expressions', { method: 'POST' }),
  // Phase 7 repository batches: imported as REVIEW (AI_GENERATED), never published
  contentBatches: () => api<{ provenance: string; import_status: string; batches: ContentBatch[] }>('/admin/content-batches'),
  importWordBatch: (batch: string) => api<{ batch: string; created: string[]; exists: string[]; rejected: string[] }>(
    '/admin/vocabulary/import-batch', { method: 'POST', body: { batch } }),
  importArticleBatch: () => api<{ added: string[]; skipped: string[] }>('/admin/articles/import-batch', { method: 'POST' }),
  importScenarioBatch: () => api<{ added: string[]; skipped: string[] }>('/admin/scenarios/import-batch', { method: 'POST' }),
  providerReadiness: () => api<ProviderReadiness>('/admin/providers/readiness'),
  // NVIDIA editorial pre-review (migration 024): advice only, never approval
  prereviewStatus: () => api<{ nvidia_configured: boolean; storage_available: boolean; prompt_version: string;
    max_per_run: number; note: string }>('/admin/prereview/status'),
  prereviewRun: (kind: PrereviewKind, opts: { ids?: string[]; limit?: number } = {}) =>
    api<{ reviewed: { id: string; outcome: string }[]; failed: { id: string; reason: string }[]; remaining: number;
      stopped?: string | null; skipped_unchanged: string[] }>(
      '/admin/prereview/run', { method: 'POST', body: { kind, ...opts }, timeoutMs: 280000 }),
  prereviewList: (kind?: PrereviewKind, outcome?: string) => {
    const sp = new URLSearchParams();
    if (kind) sp.set('kind', kind);
    if (outcome) sp.set('outcome', outcome);
    return api<{ items: PrereviewSummary[]; counts: Record<string, number>; total: number }>(`/admin/prereview?${sp.toString()}`);
  },
  prereviewDetail: (kind: string, id: string) =>
    api<{ kind: string; id: string; status?: string; provenance?: string; original: Record<string, unknown>;
      content_hash: string; review: PrereviewResult | null; older_reviews: { outcome: string; created_at: string }[] }>(
      `/admin/prereview/${kind}/${encodeURIComponent(id)}`),
  prereviewAccept: (id: string, fields: string[], contentHash: string) =>
    api(`/admin/prereview/word/${encodeURIComponent(id)}/accept`, { method: 'POST', body: { fields, content_hash: contentHash } }),
  // Real-world English / Easily Confused Words library (repository drafts; preview works before import)
  library: (kind: LibraryKind, f: LibraryQuery = {}) => api<LibraryPreview>(`/admin/library?${libraryQuery(kind, f)}`),
  libraryRecord: (kind: LibraryKind, id: string) => api<LibraryRecord>(`/admin/library/${kind}/${encodeURIComponent(id)}`),
  libraryBulk: (body: Record<string, unknown>) => api<LibraryBulkResult>(
    '/admin/library/bulk-status', { method: 'POST', body, timeoutMs: 120000 }),
  importLibrary: (kind: LibraryKind, batch?: string) => api<LibraryImport>(
    '/admin/library/import', { method: 'POST', body: batch ? { kind, batch } : { kind }, timeoutMs: 120000 }),
  editScenario: (id: string, changes: Record<string, unknown>) =>
    api<{ scenario: any; readiness: any }>(`/admin/scenarios/${id}`, { method: 'PATCH', body: changes }),
  editComparison: (id: string, changes: Record<string, unknown>) =>
    api<{ comparison: any; readiness: any }>(`/admin/comparisons/${id}`, { method: 'PATCH', body: changes }),
  comparisons: () => api<{ comparisons: AdminComparison[]; total: number }>('/admin/comparisons'),
  comparison: (id: string) => api<{ comparison: any; readiness: any; audit: any[] | null }>(`/admin/comparisons/${id}`),
  importComparisons: () => api<{ added: string[]; skipped: string[] }>('/admin/comparisons/import-curated', { method: 'POST' }),
  publishComparison: (id: string, reviewed: boolean) => api(`/admin/comparisons/${id}/publish`, { method: 'POST', body: { reviewed } }),
  archiveComparison: (id: string, reason: string) => api(`/admin/comparisons/${id}/archive`, { method: 'POST', body: { reason } }),
  getWord: (id: string) => api<{ word: ReviewWord; validation: any }>(`/admin/vocabulary/${id}`),
  regenerate: (id: string, field: string, model?: string) =>
    api<{ field: string; value: any; model: string; word: ReviewWord }>(`/admin/vocabulary/${id}/regenerate`, { method: 'POST', body: { field, model } }),
  approve: (id: string) => api(`/admin/vocabulary/${id}/approve`, { method: 'POST' }),
  publish: (id: string) => api(`/admin/vocabulary/${id}/publish`, { method: 'POST' }),
  /** The server requires a reason of at least 3 characters (kept in the audit log). */
  reject: (id: string, reason: string) => api(`/admin/vocabulary/${id}/reject`, { method: 'POST', body: { reason } }),
  translate: (text: string, target_language: string, model?: string) =>
    api<{ translation: string; model_key: string }>('/admin/ai/translate', { method: 'POST', body: { text, target_language, model } }),
  // Bulk operations
  bulkGenerate: (body: any) => api('/admin/vocabulary/bulk-generate', { method: 'POST', body }),
  // SEC-05: at most 100 ids, with the typed count the backend requires
  bulkApprove: (body: any) => api('/admin/vocabulary/bulk-approve', { method: 'POST', body: { ...body, confirm: (body?.word_ids ?? []).length } }),
  bulkReject: (body: any) => api('/admin/vocabulary/bulk-reject', { method: 'POST', body: { ...body, confirm: (body?.word_ids ?? []).length } }),
  // Embeddings
  embeddingStatus: () => api('/admin/embeddings/status'),
  createEmbeddingJob: (body: any) => api('/admin/embeddings/jobs', { method: 'POST', body }),
  listEmbeddingJobs: () => api<{ jobs: any[] }>('/admin/embeddings/jobs'),
  // Model Insights
  insights: (params?: { model?: string; task?: string; days?: number }) => {
    const sp = new URLSearchParams();
    if (params?.model) sp.set('model', params.model);
    if (params?.task) sp.set('task', params.task);
    if (params?.days) sp.set('days', String(params.days));
    const qs = sp.toString();
    return api<any>(`/admin/ai/insights${qs ? `?${qs}` : ''}`);
  },
  // Visual extract (admin)
  visualExtract: (body: any) => api('/admin/ai/multimodal/extract', { method: 'POST', body }),
  // Track B: listening exercises, Listen and Repeat drills, word collections (migration 030)
  contentV2: (kind: ContentV2Kind, f: ContentV2Query, signal?: AbortSignal) => api<ContentV2List>(contentV2Query(kind, f), { signal }),
  contentV2Item: (kind: ContentV2Kind, id: string) =>
    api<ContentV2Detail>(`/admin/content/${kind}/${encodeURIComponent(id)}`),
  contentV2Publish: (kind: ContentV2Kind, id: string, reviewed: boolean) =>
    api(`/admin/content/${kind}/${encodeURIComponent(id)}/publish`, { method: 'POST', body: { reviewed } }),
  contentV2Reject: (kind: ContentV2Kind, id: string, reason: string) =>
    api(`/admin/content/${kind}/${encodeURIComponent(id)}/reject`, { method: 'POST', body: { reason } }),
  contentV2Reopen: (kind: ContentV2Kind, id: string, reason: string) =>
    api(`/admin/content/${kind}/${encodeURIComponent(id)}/reopen`, { method: 'POST', body: { reason } }),
  contentV2Bulk: (kind: ContentV2Kind, body: { ids: string[]; action: 'publish' | 'reject'; confirm: number; reason?: string; reviewed?: boolean }) =>
    api<ContentV2Bulk>(`/admin/content/${kind}/bulk-status`, { method: 'POST', body, timeoutMs: 120000 }),
};

export type { ContentV2Kind, ContentV2Query };
export type ContentV2Item = {
  id: string; title: string; level: string; group: string | null; collection: string | null; status: LibraryStatus;
  edition: string; flags: string[]; precheck?: string | null; reviewed_by?: string | null; reviewed_at?: string | null;
  edited_since_import?: boolean; stored_differs?: boolean; audio: { stored: boolean; generated_on_demand: boolean };
  meta: { sub?: string; model?: string; provider?: string; generated_at?: string; prompt_version?: string;
    dataset_version?: string; run_id?: string; content_hash?: string };
};
export type ContentV2List = {
  kind: ContentV2Kind; storage: boolean; items: ContentV2Item[]; total: number; offset: number; limit: number;
  has_more: boolean; library_total: number; by_status: Record<string, number>; by_group: Record<string, number>;
  by_level: Record<string, number>; by_collection: Record<string, number>; by_flag: Record<string, number>;
  group_names: Record<string, string>;
};
export type ContentV2Detail = {
  item: ContentV2Item; draft: Record<string, any> | null; stored: Record<string, any> | null;
  learner_preview: Record<string, any> | null;
  readiness: { ready: boolean; blocking: { code: string; message: string }[]; warnings: { code: string; message?: string }[] };
  /** Words only: the structural checks the publish route runs (broken related-word references and so on). */
  validation?: { valid: boolean; errors: { code: string; message?: string }[]; warnings: { code: string; message?: string }[] } | null;
  audit: AuditRow[] | null;
};
export type ContentV2Bulk = { kind: ContentV2Kind; action: string; changed: string[]; skipped: { id: string; status: string }[];
  blocked: { id: string; blocking: string[] }[]; conflict: string[]; not_found: string[] };


export type LibraryKind = 'scenarios' | 'comparisons';
export type LibraryStatus = 'NOT_IMPORTED' | 'DRAFT' | 'REVIEW' | 'PUBLISHED' | 'ARCHIVED';
export type LibraryQuery = { q?: string; category?: string | null; level?: string | null; status?: LibraryStatus | null;
  batch?: string | null; edition?: 'v1' | 'v2' | null; flag?: string | null; offset?: number; limit?: number };
export type LibraryItem = {
  id: string; title: string; level: string; category: string; category_name: string; batch: string;
  status: LibraryStatus; review_state: string; needs_migration: boolean; edited_since_import: boolean;
  reviewed_by?: string | null; reviewed_at?: string | null; problems: string[];
  objective?: string; headwords?: string[]; summary?: string;
  edition?: 'v1' | 'v2'; flags?: string[];
  meta?: { sub?: string; model?: string; provider?: string; generated_at?: string; prompt_version?: string;
    dataset_version?: string; run_id?: string; content_hash?: string };
};
export type LibraryPreview = {
  kind: LibraryKind; version: string; provenance: string; stored_error: string | null;
  items: LibraryItem[]; total: number; offset: number; limit: number; has_more: boolean; library_total: number;
  by_status: Record<string, number>; by_category: Record<string, number>; category_names: Record<string, string>;
  by_level: Record<string, number>; batches: Record<string, number>;
  by_edition?: Record<string, number>; by_flag?: Record<string, number>;
};
export type LibraryBulkResult = {
  kind: LibraryKind; action: 'reject' | 'publish'; changed: string[]; skipped: { id: string; status: string }[];
  blocked: { id: string; blocking: string[] }[]; conflict: string[]; not_found: string[];
};
export type LibraryRecord = {
  item: LibraryItem; draft: Record<string, any>; stored: Record<string, any> | null; problems: string[];
  readiness: { ready: boolean; blocking: { code: string; message: string }[]; warnings: { code: string; message: string }[] };
  stored_error: string | null;
};
export type LibraryImport = {
  kind: LibraryKind; version: string; batches: string[]; added: string[]; exists: string[]; needs_migration: string[];
  not_ready: { id: string; blocking: string[] }[]; failed: string[]; note?: string;
};

export function libraryQuery(kind: LibraryKind, f: LibraryQuery): string {
  const sp = new URLSearchParams({ kind, offset: String(f.offset ?? 0), limit: String(f.limit ?? 20) });
  const q = (f.q ?? '').trim();
  if (q) sp.set('q', q.slice(0, 80));
  for (const k of ['category', 'level', 'status', 'batch', 'edition', 'flag'] as const) { const v = f[k]; if (v) sp.set(k, v); }
  return sp.toString();
}

export function useIsAdmin() {
  const { user } = useAuth();
  const q = useQuery({
    queryKey: ['admin-me', user?.user_id ?? null],
    queryFn: adminApi.me,
    enabled: Boolean(user?.user_id),
    retry: 1,
    staleTime: 60 * 1000,
  });
  const permissions = q.data?.permissions ?? [];
  return {
    isAdmin: Boolean(user?.user_id && q.data?.is_admin),
    me: q.data,
    permissions,
    can: (perm: string) => canSee(permissions, perm),
    loading: Boolean(user?.user_id) && q.isLoading,
    isError: Boolean(user?.user_id) && q.isError,
    refetch: q.refetch,
  };
}
