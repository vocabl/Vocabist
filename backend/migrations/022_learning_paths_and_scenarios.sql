-- ============================================================
-- MIGRATION 022: Personal learning paths and contextual scenarios
-- Project  : Vocabist -> Supabase
-- Purpose  : learning_paths (one row per learner path; stages as JSONB, progress is
--            derived by the API from existing progress and events, so no second progress
--            system), scenarios (editorial content with the article review lifecycle),
--            create_learning_path / set_learning_path_status (idempotent, one active path
--            per learner) and set_scenario_status (status change + audit row).
-- Safety   : Additive. New tables and functions only; no existing row is changed.
--            Safe to run more than once.
-- Depends  : 003 (users), 018 (content_audit_log)
-- Run via  : Supabase SQL editor, BEFORE deploying the API release that serves
--            /paths and /scenarios.
-- Rollback : roll the API back first; then the tables and functions may be dropped
--            (no other object depends on them).
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.content_audit_log') IS NULL THEN
        RAISE EXCEPTION 'migration 022: run 018 first (public.content_audit_log is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 022a. learning_paths
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.learning_paths (
    id            TEXT PRIMARY KEY CHECK (id ~ '^lp_[a-z0-9]{8,40}$'),
    user_id       TEXT NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    goal          TEXT NOT NULL CHECK (goal IN ('everyday', 'speaking', 'professional', 'study_abroad',
                                                'academic', 'reading', 'writing', 'proficiency_test', 'career')),
    title         TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
    description   TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 600),
    level         TEXT CHECK (level IS NULL OR level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
    status        TEXT NOT NULL DEFAULT 'active'
                  CHECK (status IN ('active', 'paused', 'completed', 'abandoned')),
    stages        JSONB NOT NULL CHECK (jsonb_typeof(stages) = 'array' AND jsonb_array_length(stages) BETWEEN 1 AND 12),
    personalization JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(personalization) = 'array'),
    generator     TEXT NOT NULL DEFAULT 'rules' CHECK (generator IN ('rules', 'rules+ai')),
    request_id    TEXT CHECK (request_id IS NULL OR request_id ~ '^[A-Za-z0-9_-]{8,64}$'),
    revision      INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at  TIMESTAMPTZ
);
COMMENT ON TABLE public.learning_paths IS
    'Personal learning paths (migration 022). Stage completion is derived by the API from user_word_progress and analytics events; paths award no XP.';

CREATE UNIQUE INDEX IF NOT EXISTS learning_paths_request_unique
    ON public.learning_paths (user_id, request_id) WHERE request_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS learning_paths_one_active
    ON public.learning_paths (user_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS learning_paths_user_updated
    ON public.learning_paths (user_id, updated_at DESC);

ALTER TABLE public.learning_paths ENABLE ROW LEVEL SECURITY;   -- no policies: API (service_role) only

-- ------------------------------------------------------------
-- 022b. scenarios (same lifecycle as articles, migration 021)
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.scenarios (
    id              TEXT PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{2,79}$'),
    title           TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
    category        TEXT NOT NULL CHECK (category IN ('everyday', 'workplace', 'meetings', 'presentations', 'travel',
                                                      'shopping', 'social', 'education', 'reading_writing',
                                                      'correspondence', 'problem_solving', 'technology')),
    level           TEXT NOT NULL CHECK (level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
    objective       TEXT NOT NULL CHECK (length(objective) BETWEEN 1 AND 300),
    context         TEXT NOT NULL CHECK (length(context) BETWEEN 1 AND 1200),
    dialogue        JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(dialogue) = 'array'),
    questions       JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(questions) = 'array'),
    vocabulary      JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(vocabulary) = 'array'),
    key_expressions JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(key_expressions) = 'array'),
    regional_notes  JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(regional_notes) = 'array'),
    writing_task    JSONB CHECK (writing_task IS NULL OR jsonb_typeof(writing_task) = 'object'),
    status          TEXT NOT NULL DEFAULT 'REVIEW' CHECK (status IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED')),
    provenance      TEXT NOT NULL DEFAULT 'CURATED' CHECK (provenance IN ('CURATED', 'ADMIN', 'AI_GENERATED')),
    reviewed_by     TEXT,
    reviewed_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE public.scenarios IS
    'Contextual English scenarios (migration 022). New rows start in REVIEW; only PUBLISHED rows are served to learners.';
CREATE INDEX IF NOT EXISTS scenarios_status_level ON public.scenarios (status, level);

ALTER TABLE public.scenarios ENABLE ROW LEVEL SECURITY;        -- no policies: API (service_role) only

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['public.learning_paths', 'public.scenarios'] LOOP
        EXECUTE 'REVOKE ALL ON ' || t || ' FROM PUBLIC';
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM anon';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM authenticated';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE 'GRANT SELECT, INSERT, UPDATE ON ' || t || ' TO service_role';
        END IF;
    END LOOP;
END
$$;

-- ------------------------------------------------------------
-- 022c. create_learning_path: idempotent on (user, request_id); the new path becomes the
--       learner's only active one (any other active path is paused, never deleted).
--       A per-learner advisory lock serialises concurrent creates from several devices.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.create_learning_path(
    p_user_id     TEXT,
    p_path_id     TEXT,
    p_request_id  TEXT,
    p_goal        TEXT,
    p_title       TEXT,
    p_description TEXT,
    p_level       TEXT,
    p_stages      JSONB,
    p_generator   TEXT,
    p_personalization JSONB DEFAULT '[]'::jsonb
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_row    public.learning_paths%ROWTYPE;
    v_paused INTEGER;
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' THEN
        RAISE EXCEPTION 'create_learning_path: user is required' USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('learning_paths:' || p_user_id, 0));
    IF p_request_id IS NOT NULL THEN
        SELECT * INTO v_row FROM public.learning_paths
        WHERE user_id = p_user_id AND request_id = p_request_id;
        IF FOUND THEN
            RETURN jsonb_build_object('status', 'existing', 'path', to_jsonb(v_row));
        END IF;
    END IF;
    UPDATE public.learning_paths SET status = 'paused', updated_at = now(), revision = revision + 1
    WHERE user_id = p_user_id AND status = 'active';
    GET DIAGNOSTICS v_paused = ROW_COUNT;
    INSERT INTO public.learning_paths (id, user_id, goal, title, description, level, stages, generator,
                                       request_id, personalization)
    VALUES (p_path_id, p_user_id, p_goal, p_title, COALESCE(p_description, ''), p_level, p_stages,
            COALESCE(p_generator, 'rules'), p_request_id, COALESCE(p_personalization, '[]'::jsonb))
    RETURNING * INTO v_row;
    RETURN jsonb_build_object('status', 'created', 'paused_others', v_paused, 'path', to_jsonb(v_row));
END;
$$;

-- ------------------------------------------------------------
-- 022d. set_learning_path_status: pause / resume / abandon / complete. Resuming pauses the
--       learner's other active path. Completed and abandoned paths are final.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_learning_path_status(
    p_user_id          TEXT,
    p_path_id          TEXT,
    p_to_status        TEXT,
    p_expected_status  TEXT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_from TEXT;
    v_row  public.learning_paths%ROWTYPE;
BEGIN
    IF p_to_status IS NULL OR p_to_status NOT IN ('active', 'paused', 'completed', 'abandoned') THEN
        RAISE EXCEPTION 'set_learning_path_status: invalid status %', p_to_status USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('learning_paths:' || p_user_id, 0));
    SELECT status INTO v_from FROM public.learning_paths
    WHERE id = p_path_id AND user_id = p_user_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    IF v_from IN ('completed', 'abandoned') THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF p_to_status = 'active' THEN
        UPDATE public.learning_paths SET status = 'paused', updated_at = now(), revision = revision + 1
        WHERE user_id = p_user_id AND status = 'active' AND id <> p_path_id;
    END IF;
    UPDATE public.learning_paths
    SET status = p_to_status, updated_at = now(), revision = revision + 1,
        completed_at = CASE WHEN p_to_status = 'completed' THEN now() ELSE completed_at END
    WHERE id = p_path_id AND user_id = p_user_id
    RETURNING * INTO v_row;
    RETURN jsonb_build_object('status', 'changed', 'from', v_from, 'to', p_to_status, 'path', to_jsonb(v_row));
END;
$$;

-- ------------------------------------------------------------
-- 022e. set_scenario_status: same contract as set_article_status; audit rows use
--       word_id = 'scenario:<id>'.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_scenario_status(
    p_scenario_id      TEXT,
    p_to_status        TEXT,
    p_actor            TEXT,
    p_reason           TEXT,
    p_details          JSONB,
    p_expected_status  TEXT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_from  TEXT;
    v_audit BIGINT;
BEGIN
    IF p_to_status IS NULL OR p_to_status NOT IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED') THEN
        RAISE EXCEPTION 'set_scenario_status: invalid status %', p_to_status USING ERRCODE = '22023';
    END IF;
    IF p_actor IS NULL OR p_actor = '' THEN
        RAISE EXCEPTION 'set_scenario_status: actor is required' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NOT NULL AND jsonb_typeof(p_details) <> 'object' THEN
        RAISE EXCEPTION 'set_scenario_status: details must be an object' USING ERRCODE = '22023';
    END IF;
    SELECT status INTO v_from FROM public.scenarios WHERE id = p_scenario_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    UPDATE public.scenarios SET status = p_to_status, updated_at = now(),
           reviewed_by = CASE WHEN p_to_status = 'PUBLISHED' THEN p_actor ELSE reviewed_by END,
           reviewed_at = CASE WHEN p_to_status = 'PUBLISHED' THEN now() ELSE reviewed_at END
    WHERE id = p_scenario_id;
    INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)
    VALUES ('scenario:' || p_scenario_id, 'scenario_status_change', p_actor, v_from, p_to_status,
            left(p_reason, 500), COALESCE(p_details, '{}'::jsonb))
    RETURNING id INTO v_audit;
    RETURN jsonb_build_object('status', 'changed', 'from', v_from, 'to', p_to_status, 'audit_id', v_audit);
END;
$$;

DO $$
DECLARE
    f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'public.create_learning_path(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, JSONB, TEXT, JSONB)',
        'public.set_learning_path_status(TEXT, TEXT, TEXT, TEXT)',
        'public.set_scenario_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT)']
    LOOP
        EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM PUBLIC';
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM anon';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM authenticated';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE 'GRANT EXECUTE ON FUNCTION ' || f || ' TO service_role';
        END IF;
    END LOOP;
END
$$;

-- Verification (read-only):
--   SELECT relname, relrowsecurity FROM pg_class WHERE relname IN ('learning_paths', 'scenarios');
--   SELECT has_function_privilege('anon', 'public.create_learning_path(text,text,text,text,text,text,text,jsonb,text,jsonb)', 'EXECUTE');  -- false
