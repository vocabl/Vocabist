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

// Syllabus management (backend/admin_syllabus.py). Figures come from two versioned repository datasets and are
// labelled with the dataset they came from; a figure a dataset does not report stays null with a reason.
export type SyllabusSourceKey = 'global_exam_syllabus_v1' | 'indian_exam_content_v1';
export type SyllabusMetric = {
  label: string; total: number | null; by_source: Record<SyllabusSourceKey, number | null>; complete: boolean;
  incomplete_reason?: string;
};
export type SyllabusUnavailable = { available: false; reason: string };
export type SyllabusStorage = { available: boolean; durable: boolean; kind: string; reason: string };
export type SyllabusGeneration = {
  available: false; reason: string; checked: string[]; what_exists_instead: string; wired_to_vocabulary_jobs: false;
  generation_failures: SyllabusUnavailable; last_generation_timestamps: SyllabusUnavailable;
  source_statements: Record<SyllabusSourceKey, { available: boolean; reason: string }>;
};
export type SyllabusDashboard = {
  metrics: Record<string, SyllabusMetric>;
  sources: Record<SyllabusSourceKey, { module: string; dataset_id: string | null; dataset_retrieved_at: string | null;
    live_database_queried: false; source: string; schema_version?: number; sources_verified?: number; sources_unverified?: number }>;
  generation: SyllabusGeneration;
  review_status_vocabulary: string[];
  gaps: Record<string, number>;
  library_validation: { ok: boolean; issues: string[]; counts: Record<string, number>; note: string };
  review_storage: SyllabusStorage;
  note: string;
};
export type SyllabusExamRow = {
  exam_id: string; official_name: string | null; exam_category: string | null; country_region: string | null;
  exam_authority: string | null; official_source_url: string | null; provenance_class: string | null;
  review_status: string | null; source_verified: boolean; source_http_status: number | null;
  syllabus_state: 'with_syllabus' | 'incomplete_syllabus' | 'without_syllabus';
  sections: number; topics: number; vocabulary_sets: number; linked_lemmas: number;
};
export type SyllabusExamList = {
  dataset_id: string; total: number; offset: number; limit: number; exams: SyllabusExamRow[];
  facets: { categories: string[]; countries: string[]; review_statuses: string[] };
  state_counts: Record<string, number>; source: string; note: string;
};
export type SyllabusTopicRow = {
  topic_id: string; exam_id: string | null; exam_name: string | null; section: string | null; skill: string | null;
  title: string | null; parent_topic_id: string | null; depth: number; difficulty: string | null;
  vocabulary_set_ids: string[]; source_references: string[]; provenance_class: string | null;
  dataset_status: string | null; status: string; version: number; stale: boolean; content_hash: string;
  approval_blockers: string[];
};
export type SyllabusTopicList = {
  dataset_id: string; total: number; offset: number; limit: number; topics: SyllabusTopicRow[];
  status_counts: Record<string, number>; provenance_classes: string[]; persisted: boolean;
  review_storage: SyllabusStorage; source: string; note: string;
};
export type SyllabusVocabularySet = { set_id: string; title: string; description?: string; cefr_level: string | null;
  provenance_class: string; review_status: string; words: number };
export type SyllabusTopicDetail = {
  topic: SyllabusTopicRow; content: Record<string, unknown>;
  exam: { exam_id: string; official_name: string; official_source_url?: string; source_verified?: boolean } | null;
  parent: SyllabusTopicRow | null; children: SyllabusTopicRow[];
  vocabulary_sets: SyllabusVocabularySet[];
  sources: { source_id: string; source_url?: string; http_status?: number | null; verified_on?: string }[];
  decision: { review_status: string; version: number; reviewed_by: string; reviewed_at: string; reason: string } | null;
  events: { id: number; from_status: string; to_status: string; reviewer_id: string; reason: string; decided_at: string }[];
  allowed_transitions: string[]; persisted: boolean; review_storage: SyllabusStorage; source: string; note: string;
};
export type SyllabusExamDetail = {
  exam: Record<string, unknown>; summary: SyllabusExamRow | null;
  sections: { section_id: string; name: string; skills_assessed: string[]; duration_text: string | null }[];
  topics: SyllabusTopicRow[];
  topic_hierarchy: { topic_id: string; title: string | null; depth: number; parent_topic_id: string | null; status: string }[];
  vocabulary_sets: SyllabusVocabularySet[]; linked_lemmas: string[];
  gaps: { topics_without_vocabulary_set: string[]; has_no_topics: boolean };
  persisted: boolean; review_storage: SyllabusStorage; source: string; note: string;
};
export type SyllabusGaps = {
  exams_without_topics: { exam_id: string; official_name: string | null; exam_category: string | null;
    country_region: string | null; sections: number; syllabus_state: string }[];
  topics_without_vocabulary_set: { topic_id: string; exam_id: string | null; section: string | null;
    title: string | null; provenance_class: string | null }[];
  vocabulary_sets_not_linked_to_a_topic: { set_id: string; title: string; cefr_level: string | null; words: number }[];
  published_sections_without_a_topic: { exam_id: string; section_id: string | null; name: string | null }[];
  counts: Record<string, number>; limit: number; source: string; note: string;
};
export type SyllabusBulkResult = {
  succeeded: { topic_id: string; version: number }[];
  failed: number;
  skipped: { topic_id: string; code: string; status?: string }[];
  errors: { topic_id: string; code: string; message?: string; blockers?: string[] }[];
  counts: { requested: number; succeeded: number; failed: number; skipped: number };
  to_status: string; persisted: boolean; review_storage: SyllabusStorage; note: string;
};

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
