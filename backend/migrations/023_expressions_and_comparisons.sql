-- ============================================================
-- MIGRATION 023: Phrasal verbs, idioms, expressions and confused-word comparisons
-- Project  : Vocabist -> Supabase
-- Purpose  : Expressions are vocabulary, so they stay in public.words (same review
--            lifecycle, same FSRS-6 progress, same graph) with an entry_type and a few
--            optional fields. Confused-word comparisons get their own editorial table
--            with the article / scenario lifecycle, and set_comparison_status.
--            Scenarios gain response_tasks (learner writes or says a reply).
-- Safety   : Additive. Every existing word keeps entry_type 'word'; no row is changed.
--            Safe to run more than once.
-- Depends  : 002 (words), 018 (content_audit_log), 022 (scenarios)
-- Run via  : Supabase SQL editor, BEFORE deploying the API release that serves
--            /comparisons, /speaking and expression practice.
-- Rollback : roll the API back first; the new columns and the table can stay (the old
--            API ignores them) or be dropped.
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.scenarios') IS NULL THEN
        RAISE EXCEPTION 'migration 023: run 022 first (public.scenarios is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 023a. words: entry types and expression fields
-- ------------------------------------------------------------
ALTER TABLE public.words
    ADD COLUMN IF NOT EXISTS entry_type      TEXT  NOT NULL DEFAULT 'word',
    ADD COLUMN IF NOT EXISTS phrasal         JSONB,
    ADD COLUMN IF NOT EXISTS literal_meaning TEXT,
    ADD COLUMN IF NOT EXISTS regional_notes  JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS dialogue        JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS practice_items  JSONB NOT NULL DEFAULT '{}'::jsonb;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'words_entry_type_check') THEN
        ALTER TABLE public.words ADD CONSTRAINT words_entry_type_check
            CHECK (entry_type IN ('word', 'phrasal_verb', 'idiom', 'expression'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'words_expression_json_shapes') THEN
        ALTER TABLE public.words ADD CONSTRAINT words_expression_json_shapes
            CHECK ((phrasal IS NULL OR jsonb_typeof(phrasal) = 'object')
                   AND jsonb_typeof(regional_notes) = 'array'
                   AND jsonb_typeof(dialogue) = 'array'
                   AND jsonb_typeof(practice_items) = 'object');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'words_phrasal_only_for_phrasal_verbs') THEN
        ALTER TABLE public.words ADD CONSTRAINT words_phrasal_only_for_phrasal_verbs
            CHECK (phrasal IS NULL OR entry_type = 'phrasal_verb');
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS words_entry_type_status ON public.words (entry_type, status);

-- ------------------------------------------------------------
-- 023b. word_comparisons (borrow vs lend ...): article / scenario lifecycle
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.word_comparisons (
    id            TEXT PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{2,79}$'),
    title         TEXT NOT NULL CHECK (length(title) BETWEEN 3 AND 120),
    level         TEXT NOT NULL CHECK (level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
    headwords     JSONB NOT NULL CHECK (jsonb_typeof(headwords) = 'array' AND jsonb_array_length(headwords) BETWEEN 2 AND 4),
    summary       TEXT NOT NULL CHECK (length(summary) BETWEEN 10 AND 600),
    items         JSONB NOT NULL CHECK (jsonb_typeof(items) = 'array'),
    typical_errors JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(typical_errors) = 'array'),
    questions     JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(questions) = 'array'),
    regional_notes JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(regional_notes) = 'array'),
    status        TEXT NOT NULL DEFAULT 'REVIEW' CHECK (status IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED')),
    provenance    TEXT NOT NULL DEFAULT 'CURATED' CHECK (provenance IN ('CURATED', 'ADMIN', 'AI_GENERATED')),
    reviewed_by   TEXT,
    reviewed_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE public.word_comparisons IS
    'Commonly confused words (migration 023). New rows start in REVIEW; only PUBLISHED rows reach learners.';
CREATE INDEX IF NOT EXISTS word_comparisons_status ON public.word_comparisons (status, level);
ALTER TABLE public.word_comparisons ENABLE ROW LEVEL SECURITY;   -- no policies: API (service_role) only

-- ------------------------------------------------------------
-- 023c. scenarios: reply tasks (written or spoken answer to a turn)
-- ------------------------------------------------------------
ALTER TABLE public.scenarios
    ADD COLUMN IF NOT EXISTS response_tasks JSONB NOT NULL DEFAULT '[]'::jsonb;
-- "Meeting people" becomes a category (022 created the inline check as scenarios_category_check).
ALTER TABLE public.scenarios DROP CONSTRAINT IF EXISTS scenarios_category_check;
ALTER TABLE public.scenarios ADD CONSTRAINT scenarios_category_check
    CHECK (category IN ('everyday', 'meeting_people', 'workplace', 'meetings', 'presentations', 'travel', 'shopping',
                        'social', 'education', 'reading_writing', 'correspondence', 'problem_solving', 'technology'));

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'scenarios_response_tasks_array') THEN
        ALTER TABLE public.scenarios ADD CONSTRAINT scenarios_response_tasks_array
            CHECK (jsonb_typeof(response_tasks) = 'array');
    END IF;
END
$$;

DO $$
BEGIN
    EXECUTE 'REVOKE ALL ON public.word_comparisons FROM PUBLIC';
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON public.word_comparisons FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON public.word_comparisons FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE ON public.word_comparisons TO service_role';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 023d. set_comparison_status: same contract as set_scenario_status; audit rows use
--       word_id = 'comparison:<id>'.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_comparison_status(
    p_comparison_id    TEXT,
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
        RAISE EXCEPTION 'set_comparison_status: invalid status %', p_to_status USING ERRCODE = '22023';
    END IF;
    IF p_actor IS NULL OR p_actor = '' THEN
        RAISE EXCEPTION 'set_comparison_status: actor is required' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NOT NULL AND jsonb_typeof(p_details) <> 'object' THEN
        RAISE EXCEPTION 'set_comparison_status: details must be an object' USING ERRCODE = '22023';
    END IF;
    SELECT status INTO v_from FROM public.word_comparisons WHERE id = p_comparison_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    UPDATE public.word_comparisons SET status = p_to_status, updated_at = now(),
           reviewed_by = CASE WHEN p_to_status = 'PUBLISHED' THEN p_actor ELSE reviewed_by END,
           reviewed_at = CASE WHEN p_to_status = 'PUBLISHED' THEN now() ELSE reviewed_at END
    WHERE id = p_comparison_id;
    INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)
    VALUES ('comparison:' || p_comparison_id, 'comparison_status_change', p_actor, v_from, p_to_status,
            left(p_reason, 500), COALESCE(p_details, '{}'::jsonb))
    RETURNING id INTO v_audit;
    RETURN jsonb_build_object('status', 'changed', 'from', v_from, 'to', p_to_status, 'audit_id', v_audit);
END;
$$;

DO $$
DECLARE
    f TEXT := 'public.set_comparison_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT)';
BEGIN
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
END
$$;

-- Verification (read-only):
--   SELECT entry_type, count(*) FROM public.words GROUP BY 1;          -- existing rows: 'word'
--   SELECT relrowsecurity FROM pg_class WHERE relname = 'word_comparisons';  -- true
