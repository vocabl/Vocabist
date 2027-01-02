-- ============================================================
-- MIGRATION 046 (PROPOSED): Admin 2.0 platform features
-- Project  : Vocabist -> Supabase (STAGING/PROD ONLY WITH OWNER APPROVAL)
-- Blueprint: docs/ADMIN_2_0_AUDIT_AND_BLUEPRINT.md, SC-04, SC-05 and the support centre / analytics phases
--
-- Creates (all RLS on, no client policies, service_role only; every change is also written to
-- admin_action_log by the API, migration 045):
--   1. public.platform_flags: feature flags from the code catalogue (admin_platform.FLAG_CATALOGUE).
--      The key must not name a protected area (XP, FSRS, entitlements, TTS, Lightning/Bolt, routing,
--      budgets, admin roles): a CHECK refuses it even if the API were bypassed.
--   2. public.announcements: drafts, schedules and publications (plain text, bounded length).
--   3. public.support_cases and public.support_case_notes (notes are append-only).
--   4. public.admin_metrics(p_from date, p_to date): aggregate platform figures for the admin
--      dashboard, computed from existing tables only (users, analytics_events, user_word_progress, words,
--      and game_sessions / ai_generation_jobs only when they exist). Returns counts, never rows about a
--      person. SECURITY INVOKER; EXECUTE for service_role only.
--
-- Safety   : Additive. Changes no existing table, row or function. Reads, never writes, learning data.
-- Depends  : 003, 004, 006, 017 (first_mastered_at), 045 (admin_action_log, for the API's audit)
-- Rollback : backend/migrations/proposed/046_admin_platform_rollback.sql
-- Verify   : backend/migrations/verify/046_functional_check.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.users') IS NULL OR to_regclass('public.analytics_events') IS NULL
       OR to_regclass('public.user_word_progress') IS NULL THEN
        RAISE EXCEPTION 'migration 046: users / analytics_events / user_word_progress missing (apply 003-006)'
            USING ERRCODE = '55000';
    END IF;
    IF to_regclass('public.admin_action_log') IS NULL THEN
        RAISE EXCEPTION 'migration 046: admin_action_log missing (apply 045 first)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------------ feature flags
CREATE TABLE IF NOT EXISTS public.platform_flags (
    key             TEXT        PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]{2,59}$')
                                CHECK (key !~ '(fsrs|xp|srs|entitle|subscription|billing|tier|tts|audio|nemotron|lightning|bolt|routing|budget|role|permission)'),
    enabled         BOOLEAN     NOT NULL DEFAULT false,
    rollout_percent INTEGER     NOT NULL DEFAULT 100 CHECK (rollout_percent BETWEEN 0 AND 100),
    platforms       TEXT[]      NOT NULL DEFAULT '{}' CHECK (platforms <@ ARRAY['ios', 'android', 'web']::text[]),
    version         BIGINT      NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_by      TEXT        NOT NULL CHECK (length(updated_by) BETWEEN 1 AND 128),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------------ announcements
CREATE TABLE IF NOT EXISTS public.announcements (
    id            TEXT        PRIMARY KEY CHECK (id ~ '^ann_[a-f0-9]{16}$'),
    title         TEXT        NOT NULL CHECK (length(title) BETWEEN 3 AND 80),
    body          TEXT        NOT NULL CHECK (length(body) BETWEEN 3 AND 500),
    audience      TEXT        NOT NULL DEFAULT 'all' CHECK (audience IN ('all', 'free', 'pro')),
    platforms     TEXT[]      NOT NULL DEFAULT '{}' CHECK (platforms <@ ARRAY['ios', 'android', 'web']::text[]),
    status        TEXT        NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'SCHEDULED', 'PUBLISHED', 'ARCHIVED')),
    starts_at     TIMESTAMPTZ,
    ends_at       TIMESTAMPTZ,
    version       BIGINT      NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_by    TEXT        NOT NULL,
    updated_by    TEXT        NOT NULL,
    scheduled_by  TEXT,
    published_by  TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (ends_at IS NULL OR starts_at IS NULL OR ends_at > starts_at),
    CHECK (status <> 'SCHEDULED' OR (starts_at IS NOT NULL AND scheduled_by IS NOT NULL)),
    CHECK (status <> 'PUBLISHED' OR published_by IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS announcements_status_idx ON public.announcements (status, starts_at);

-- ------------------------------------------------------------------ support cases
CREATE TABLE IF NOT EXISTS public.support_cases (
    id            TEXT        PRIMARY KEY CHECK (id ~ '^case_[a-f0-9]{16}$'),
    user_id       TEXT        NOT NULL REFERENCES public.users (user_id) ON DELETE CASCADE,
    subject       TEXT        NOT NULL CHECK (length(subject) BETWEEN 3 AND 120),
    category      TEXT        NOT NULL CHECK (category IN ('account', 'sign_in', 'billing', 'learning', 'content', 'technical', 'other')),
    priority      TEXT        NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high')),
    status        TEXT        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'escalated', 'resolved')),
    opened_by     TEXT        NOT NULL,
    assigned_to   TEXT,
    resolution    TEXT        CHECK (resolution IS NULL OR length(resolution) <= 500),
    version       BIGINT      NOT NULL DEFAULT 1,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at   TIMESTAMPTZ,
    CHECK (status <> 'resolved' OR (resolution IS NOT NULL AND resolved_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS support_cases_user_idx ON public.support_cases (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS support_cases_status_idx ON public.support_cases (status, updated_at DESC);

CREATE TABLE IF NOT EXISTS public.support_case_notes (
    id          BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id     TEXT        NOT NULL REFERENCES public.support_cases (id) ON DELETE CASCADE,
    author      TEXT        NOT NULL CHECK (length(author) BETWEEN 1 AND 128),
    body        TEXT        NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS support_case_notes_case_idx ON public.support_case_notes (case_id, id);

CREATE OR REPLACE FUNCTION public.support_case_notes_append_only()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    -- a cascade from deleting the case (account deletion) is allowed; an edit or a single delete is not
    IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'support_case_notes is append-only (% refused)', TG_OP USING ERRCODE = '42501';
END
$$;
DROP TRIGGER IF EXISTS support_case_notes_no_change ON public.support_case_notes;
CREATE TRIGGER support_case_notes_no_change
    BEFORE UPDATE OR DELETE ON public.support_case_notes
    FOR EACH ROW EXECUTE FUNCTION public.support_case_notes_append_only();

-- ------------------------------------------------------------------ privileges
ALTER TABLE public.platform_flags ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.announcements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.support_cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.support_case_notes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.platform_flags, public.announcements, public.support_cases, public.support_case_notes FROM PUBLIC;
REVOKE ALL ON FUNCTION public.support_case_notes_append_only() FROM PUBLIC;

-- ------------------------------------------------------------------ aggregate metrics
CREATE OR REPLACE FUNCTION public.admin_metrics(p_from date, p_to date)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_from  timestamptz;
    v_to    timestamptz;
    v_out   jsonb;
    v_games jsonb := NULL;
    v_jobs  jsonb := NULL;
BEGIN
    IF p_from IS NULL OR p_to IS NULL OR p_to < p_from OR p_to - p_from > 366 THEN
        RAISE EXCEPTION 'admin_metrics: the range must be 0-366 days' USING ERRCODE = '22023';
    END IF;
    v_from := p_from::timestamp AT TIME ZONE 'UTC';
    v_to := (p_to + 1)::timestamp AT TIME ZONE 'UTC';

    WITH days AS (
        SELECT d::date AS day FROM generate_series(p_from, p_to, interval '1 day') AS d
    ), answers AS (
        SELECT e.user_id, (e.created_at AT TIME ZONE 'UTC')::date AS day,
               COALESCE((e.props->>'new_word')::boolean, false) AS new_word,
               COALESCE((e.props->>'correct')::boolean, false) AS correct
          FROM public.analytics_events e
         WHERE e.event = 'answer_submitted' AND e.created_at >= v_from AND e.created_at < v_to
    ), per_day AS (
        SELECT d.day,
               (SELECT count(*) FROM public.users u
                 WHERE (u.created_at AT TIME ZONE 'UTC')::date = d.day) AS registrations,
               (SELECT count(DISTINCT a.user_id) FROM answers a WHERE a.day = d.day) AS active_users,
               (SELECT count(*) FROM answers a WHERE a.day = d.day) AS answers,
               (SELECT count(*) FROM answers a WHERE a.day = d.day AND a.correct) AS correct_answers,
               (SELECT count(*) FROM answers a WHERE a.day = d.day AND a.new_word) AS new_word_answers,
               (SELECT count(*) FROM answers a WHERE a.day = d.day AND NOT a.new_word) AS review_answers
          FROM days d
    )
    SELECT jsonb_build_object(
        'range', jsonb_build_object('from', p_from, 'to', p_to, 'timezone', 'UTC'),
        'users_total', (SELECT count(*) FROM public.users),
        'registrations_in_range', (SELECT coalesce(sum(registrations), 0) FROM per_day),
        'active_users', jsonb_build_object(
            'dau', (SELECT count(DISTINCT user_id) FROM public.analytics_events
                     WHERE event = 'answer_submitted' AND created_at >= (p_to::timestamp AT TIME ZONE 'UTC') AND created_at < v_to),
            'wau', (SELECT count(DISTINCT user_id) FROM public.analytics_events
                     WHERE event = 'answer_submitted' AND created_at >= ((p_to - 6)::timestamp AT TIME ZONE 'UTC') AND created_at < v_to),
            'mau', (SELECT count(DISTINCT user_id) FROM public.analytics_events
                     WHERE event = 'answer_submitted' AND created_at >= ((p_to - 29)::timestamp AT TIME ZONE 'UTC') AND created_at < v_to),
            'definition', 'distinct accounts with at least one answer_submitted event in the UTC window ending on "to"'),
        'daily', (SELECT coalesce(jsonb_agg(jsonb_build_object(
                     'date', day, 'registrations', registrations, 'active_users', active_users, 'answers', answers,
                     'correct_answers', correct_answers, 'new_word_answers', new_word_answers,
                     'review_answers', review_answers) ORDER BY day), '[]'::jsonb) FROM per_day),
        'vocabulary_progress', jsonb_build_object(
            'learners_with_progress', (SELECT count(DISTINCT user_id) FROM public.user_word_progress),
            'words_in_progress', (SELECT count(*) FROM public.user_word_progress
                                   WHERE status IN ('LEARNING', 'RECALLING', 'MASTERED')),
            'words_mastered', (SELECT count(*) FROM public.user_word_progress WHERE status = 'MASTERED'),
            'reviews_due_now', (SELECT count(*) FROM public.user_word_progress
                                 WHERE next_review_at IS NOT NULL AND next_review_at <= now()),
            'mastered_in_range', (SELECT count(*) FROM public.user_word_progress
                                   WHERE first_mastered_at >= v_from AND first_mastered_at < v_to)),
        'retention', (
            SELECT coalesce(jsonb_agg(jsonb_build_object('cohort_week', w.week_start, 'size', w.size,
                       'returned_week_1', w.r1, 'returned_week_4', w.r4) ORDER BY w.week_start), '[]'::jsonb)
              FROM (
                SELECT c.week_start, count(*) AS size,
                       count(*) FILTER (WHERE EXISTS (
                           SELECT 1 FROM public.analytics_events e WHERE e.user_id = c.user_id
                              AND e.event = 'answer_submitted'
                              AND e.created_at >= c.week_start + interval '7 days'
                              AND e.created_at <  c.week_start + interval '14 days')) AS r1,
                       count(*) FILTER (WHERE EXISTS (
                           SELECT 1 FROM public.analytics_events e WHERE e.user_id = c.user_id
                              AND e.event = 'answer_submitted'
                              AND e.created_at >= c.week_start + interval '28 days'
                              AND e.created_at <  c.week_start + interval '35 days')) AS r4
                  FROM (SELECT u.user_id, date_trunc('week', u.created_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS week_start
                          FROM public.users u
                         WHERE u.created_at >= v_from AND u.created_at < v_to) c
                 GROUP BY c.week_start) w),
        'content_status', (SELECT coalesce(jsonb_object_agg(status, n), '{}'::jsonb)
                             FROM (SELECT status, count(*) AS n FROM public.words GROUP BY status) s)
    ) INTO v_out;

    IF to_regclass('public.game_sessions') IS NOT NULL THEN
        EXECUTE $q$
            SELECT jsonb_build_object(
                'sessions', count(*),
                'completed', count(*) FILTER (WHERE status = 'completed'),
                'players', count(DISTINCT user_id),
                'by_game', coalesce((SELECT jsonb_object_agg(game_id, n) FROM (
                    SELECT game_id, count(*) AS n FROM public.game_sessions
                     WHERE started_at >= $1 AND started_at < $2 GROUP BY game_id) g), '{}'::jsonb))
              FROM public.game_sessions WHERE started_at >= $1 AND started_at < $2
        $q$ INTO v_games USING v_from, v_to;
    END IF;
    IF to_regclass('public.ai_generation_jobs') IS NOT NULL THEN
        EXECUTE $q$
            SELECT coalesce(jsonb_object_agg(status, n), '{}'::jsonb)
              FROM (SELECT status, count(*) AS n FROM public.ai_generation_jobs
                     WHERE created_at >= $1 AND created_at < $2 GROUP BY status) j
        $q$ INTO v_jobs USING v_from, v_to;
    END IF;
    RETURN v_out || jsonb_build_object(
        'games', coalesce(v_games, jsonb_build_object('available', false)),
        'generation_jobs', coalesce(v_jobs, jsonb_build_object('available', false)));
END
$$;
REVOKE ALL ON FUNCTION public.admin_metrics(date, date) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE public.platform_flags, public.announcements, public.support_cases, public.support_case_notes FROM anon;
        REVOKE ALL ON FUNCTION public.admin_metrics(date, date), public.support_case_notes_append_only() FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE public.platform_flags, public.announcements, public.support_cases, public.support_case_notes FROM authenticated;
        REVOKE ALL ON FUNCTION public.admin_metrics(date, date), public.support_case_notes_append_only() FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        REVOKE ALL ON TABLE public.platform_flags, public.announcements, public.support_cases, public.support_case_notes FROM service_role;
        GRANT SELECT, INSERT, UPDATE ON TABLE public.platform_flags, public.announcements, public.support_cases TO service_role;
        GRANT SELECT, INSERT ON TABLE public.support_case_notes TO service_role;
        GRANT EXECUTE ON FUNCTION public.admin_metrics(date, date) TO service_role;
    END IF;
END
$$;
