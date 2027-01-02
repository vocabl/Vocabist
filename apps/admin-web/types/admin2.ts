// Admin 2.0 backend response types (backend/admin_platform.py). Only what the pages read.

export type DailyMetric = {
  date: string; registrations: number; active_users: number; answers: number; correct_answers: number;
  new_word_answers: number; review_answers: number;
};
export type Metrics = {
  range: { from: string; to: string; timezone: string };
  users_total: number; registrations_in_range: number;
  active_users: { dau: number; wau: number; mau: number; definition: string };
  daily: DailyMetric[];
  vocabulary_progress: { learners_with_progress: number; words_in_progress: number; words_mastered: number;
    reviews_due_now: number; mastered_in_range: number };
  retention: { cohort_week: string; size: number; returned_week_1: number; returned_week_4: number }[];
  content_status: Record<string, number>;
  games: { available?: false; sessions?: number; completed?: number; players?: number; by_game?: Record<string, number> };
  generation_jobs: Record<string, number> & { available?: false };
  source: string;
};

export type AdminUser = {
  user_id: string; email: string | null; name: string | null; created_at: string | null; tier: string;
  pro_until: string | null; email_verified: boolean | null; onboarded: boolean | null; auth_methods: string[];
};
export type UserList = { total: number; users: AdminUser[]; email_masked: boolean };
export type Activity = {
  last_active_at: string | null; active_sessions: number; answers_30_days: number;
  last_30_days: { date: string; answers: number; correct: number; new_words: number }[];
  vocabulary: { words_started: number; words_learning: number; words_mastered: number; reviews_due: number };
  games: { sessions: number; completed: number; last_played_at: string | null } | null;
  support_history: { event: string; created_at: string }[];
};
export type SupportCase = {
  id: string; user_id: string; subject: string; category: string; priority: string; status: 'open' | 'escalated' | 'resolved';
  opened_by: string; assigned_to: string | null; resolution: string | null; version: number; created_at: string;
  updated_at: string; resolved_at: string | null;
};
export type CaseNote = { id: number; case_id: string; author: string; body: string; created_at: string };
export type UserDetail = {
  user: AdminUser; email_masked: boolean; learning: { xp: number; streak: number; read_only: true };
  activity: Activity | null; support_cases: SupportCase[] | null;
  can: { revoke_sessions: boolean; resend_verification: boolean; password_reset: boolean; billing: boolean;
    grant_pro: boolean; cases: boolean };
};
export type BillingEvent = { provider: string; event_type: string | null; outcome: string; received_at: string; reference: string; event_id?: string };

export type Flag = {
  key: string; enabled: boolean; rollout_percent: number; platforms: string[]; version: number; updated_by: string | null;
  updated_at: string | null; stored: boolean; description: string; default: boolean; privileged: boolean; scope: string;
};
export type Announcement = {
  id: string; title: string; body: string; audience: 'all' | 'free' | 'pro'; platforms: string[];
  status: 'DRAFT' | 'SCHEDULED' | 'PUBLISHED' | 'ARCHIVED'; starts_at: string | null; ends_at: string | null; version: number;
  created_by: string; updated_by: string; scheduled_by: string | null; published_by: string | null; created_at: string; updated_at: string;
};

export type GameInfo = { id: string; name: string; tagline?: string; category: string; availability: string;
  difficulty_levels: string[]; estimated_minutes?: number; scoring?: Record<string, unknown> };
export type GuessImageAsset = { asset_id: string; headword: string; cefr?: string; category?: string; source?: string;
  source_url?: string; creator?: string; licence?: string; licence_url?: string; attribution?: string; issues: string[]; file: string };

export type AuditEntry = { source: string; source_id: string; at: string; actor: string; action: string; subject_type: string;
  subject_id: string | null; result: string; reason: string | null; details: Record<string, unknown> | null };

export type AdminRow = {
  user_id: string; email: string | null; account_exists: boolean; allowlisted: boolean; roles: string[];
  environment_roles: string[]; app_roles: string[]; app_version: number; app_assigned_by: string | null;
  app_updated_at: string | null; manageable: boolean; manage_block: string | null; source: string;
};
export type RoleHistory = {
  id: number; at: string; action: string; actor_user_id: string; subject_id: string | null; result: string;
  reason: string | null; before: { roles?: string[]; app_roles?: string[] } | null;
  after: { roles?: string[]; app_roles?: string[] } | null; details: Record<string, unknown>;
};
export type AdminsInfo = {
  admins: AdminRow[];
  diagnostics: { ok: boolean; problems: string[]; super_admins: number; admins_with_roles: number; session_max_hours: number;
    role_map_version: string; in_app_roles?: string };
  history: RoleHistory[];
  management: { enabled: boolean; store: 'off' | 'ok' | 'unavailable'; can_manage: boolean; assignable_roles: string[] };
  managed_in: string; note: string;
};
export type PermissionCatalogue = { permissions: Record<string, string>; step_up: string[]; roles: Record<string, string[]> };

export type ExamReviewItem = {
  fingerprint: string; exam_slug: string | null; record_kind: string | null; section: string | null; label: string;
  source_id: string | null; source_title: string | null; source_type: string | null; license_status: string | null;
  dataset_status: string | null; status: string; version: number; stale: boolean; approval_blockers: string[];
};
export type ExamReviewList = {
  dataset_id: string; total: number; offset: number; limit: number; items: ExamReviewItem[];
  status_counts: Record<string, number>; exams: string[]; persisted: boolean; store: string; note: string;
};
export type ExamReviewDetail = {
  item: ExamReviewItem; content: Record<string, unknown>; answer_index: number | null;
  source: { source_id: string; title?: string; publisher?: string; source_url?: string; source_type?: string;
    license_status?: string; retrieved_at?: string; verification_status?: string; notes?: string;
    validation: { ok: boolean; issues: string[]; is_official_domain: boolean };
    freshness: { needs_reverification: boolean; flags: string[] } } | null;
  decision: { review_status: string; version: number; reviewed_by: string; reviewed_at: string; reason: string } | null;
  events: { id: number; from_status: string; to_status: string; reviewer_id: string; reason: string; decided_at: string }[];
  allowed_transitions: string[]; persisted: boolean; learner_visibility: string;
};
