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

export type AdminsInfo = {
  admins: { user_id: string; email: string | null; account_exists: boolean; roles: string[]; source: string }[];
  diagnostics: { ok: boolean; problems: string[]; super_admins: number; admins_with_roles: number; session_max_hours: number;
    role_map_version: string };
  history: { id: number; at: string; action: string; subject_id: string | null; before: { roles?: string[] } | null;
    after: { roles?: string[] } | null; details: Record<string, unknown> }[];
  managed_in: string; note: string;
};
export type PermissionCatalogue = { permissions: Record<string, string>; step_up: string[]; roles: Record<string, string[]> };
