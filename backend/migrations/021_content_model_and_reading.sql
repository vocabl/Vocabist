-- ============================================================
-- MIGRATION 021: Richer word content, reviewer record, reviewed reading articles
-- Project  : Vocabist -> Supabase
-- Purpose  : * words: register (formal / neutral / informal / technical), grammar
--              patterns ("decide to do something"), domains (work, travel, ...), and
--              who published the word and when (reviewed_by / reviewed_at).
--            * articles: the same review lifecycle as words (status, provenance,
--              reviewer), comprehension questions, key expressions and vocabulary
--              notes; set_article_status (status change + audit row in one
--              transaction, like set_word_status).
--            * set_word_status (018) records the reviewer when a word is published.
-- Safety   : Additive. Existing articles become status PUBLISHED / provenance CURATED,
--            so what students see does not change. No word changes status. Columns
--            are nullable or defaulted; constraints accept every existing row.
--            Safe to run more than once.
-- Depends  : 001 (articles), 002 (words), 018 (content_audit_log, set_word_status)
-- Run via  : Supabase SQL editor, BEFORE deploying the API release that reads
--            articles.status (docs/LEARNING_PLATFORM.md).
-- Rollback : roll the API back first; the columns can stay.
-- ============================================================

DO $$
BEGIN
    IF to_regprocedure('public.set_word_status(text,text,text,text,jsonb,text)') IS NULL THEN
        RAISE EXCEPTION 'migration 021: run 018 first (public.set_word_status is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 021a. words
-- ------------------------------------------------------------
ALTER TABLE public.words
    ADD COLUMN IF NOT EXISTS register          TEXT,
    ADD COLUMN IF NOT EXISTS grammar_patterns  JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS domains           TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS reviewed_by       TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_at       TIMESTAMPTZ;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'words_register_check') THEN
        ALTER TABLE public.words ADD CONSTRAINT words_register_check
            CHECK (register IS NULL OR register IN ('formal', 'neutral', 'informal', 'technical'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'words_grammar_patterns_array') THEN
        ALTER TABLE public.words ADD CONSTRAINT words_grammar_patterns_array
            CHECK (jsonb_typeof(grammar_patterns) = 'array' AND jsonb_array_length(grammar_patterns) <= 20);
    END IF;
END
$$;

COMMENT ON COLUMN public.words.register IS 'formal | neutral | informal | technical; NULL = not reviewed (do not guess).';
COMMENT ON COLUMN public.words.grammar_patterns IS 'Common patterns, e.g. ["decide to do something", "decide on something"].';
COMMENT ON COLUMN public.words.domains IS 'Context labels, e.g. {work, education, travel}.';
COMMENT ON COLUMN public.words.reviewed_by IS 'Administrator user id who last published the word (set_word_status).';

-- ------------------------------------------------------------
-- 021b. articles
-- ------------------------------------------------------------
ALTER TABLE public.articles
    ADD COLUMN IF NOT EXISTS status           TEXT NOT NULL DEFAULT 'PUBLISHED',
    ADD COLUMN IF NOT EXISTS provenance       TEXT NOT NULL DEFAULT 'CURATED',
    ADD COLUMN IF NOT EXISTS questions        JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS key_expressions  JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS vocabulary       JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS reviewed_by      TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_at      TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS updated_at       TIMESTAMPTZ;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'articles_status_check') THEN
        ALTER TABLE public.articles ADD CONSTRAINT articles_status_check
            CHECK (status IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'articles_json_arrays') THEN
        ALTER TABLE public.articles ADD CONSTRAINT articles_json_arrays
            CHECK (jsonb_typeof(questions) = 'array' AND jsonb_typeof(key_expressions) = 'array'
                   AND jsonb_typeof(vocabulary) = 'array' AND jsonb_array_length(questions) <= 20);
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS articles_status_level_idx ON public.articles (status, level);
COMMENT ON COLUMN public.articles.questions IS
    'Comprehension questions [{question, options[], answer (index), explanation}] (content_quality.article_readiness).';

-- ------------------------------------------------------------
-- 021c. set_word_status: as in 018, plus the reviewer on publish
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_word_status(
    p_word_id          TEXT,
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
    v_rows  INTEGER;
    v_audit BIGINT;
BEGIN
    IF p_to_status IS NULL OR p_to_status NOT IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED') THEN
        RAISE EXCEPTION 'set_word_status: invalid status %', p_to_status USING ERRCODE = '22023';
    END IF;
    IF p_actor IS NULL OR p_actor = '' THEN
        RAISE EXCEPTION 'set_word_status: actor is required' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NOT NULL AND jsonb_typeof(p_details) <> 'object' THEN
        RAISE EXCEPTION 'set_word_status: details must be an object' USING ERRCODE = '22023';
    END IF;
    SELECT status INTO v_from FROM public.words WHERE id = p_word_id FOR UPDATE;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows = 0 THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    UPDATE public.words SET status = p_to_status, updated_at = now(),
           reviewed_by = CASE WHEN p_to_status = 'PUBLISHED' THEN p_actor ELSE reviewed_by END,
           reviewed_at = CASE WHEN p_to_status = 'PUBLISHED' THEN now() ELSE reviewed_at END
    WHERE id = p_word_id;
    INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)
    VALUES (p_word_id, 'status_change', p_actor, v_from, p_to_status, left(p_reason, 500),
            COALESCE(p_details, '{}'::jsonb))
    RETURNING id INTO v_audit;
    RETURN jsonb_build_object('status', 'changed', 'from', v_from, 'to', p_to_status, 'audit_id', v_audit);
END;
$$;

-- ------------------------------------------------------------
-- 021d. set_article_status: same contract for articles. Audit rows use
--       word_id = 'article:<id>' (content_audit_log has no foreign key).
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_article_status(
    p_article_id       TEXT,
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
    v_rows  INTEGER;
    v_audit BIGINT;
BEGIN
    IF p_to_status IS NULL OR p_to_status NOT IN ('DRAFT', 'REVIEW', 'PUBLISHED', 'ARCHIVED') THEN
        RAISE EXCEPTION 'set_article_status: invalid status %', p_to_status USING ERRCODE = '22023';
    END IF;
    IF p_actor IS NULL OR p_actor = '' THEN
        RAISE EXCEPTION 'set_article_status: actor is required' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NOT NULL AND jsonb_typeof(p_details) <> 'object' THEN
        RAISE EXCEPTION 'set_article_status: details must be an object' USING ERRCODE = '22023';
    END IF;
    SELECT status INTO v_from FROM public.articles WHERE id = p_article_id FOR UPDATE;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows = 0 THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    UPDATE public.articles SET status = p_to_status, updated_at = now(),
           reviewed_by = CASE WHEN p_to_status = 'PUBLISHED' THEN p_actor ELSE reviewed_by END,
           reviewed_at = CASE WHEN p_to_status = 'PUBLISHED' THEN now() ELSE reviewed_at END
    WHERE id = p_article_id;
    INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)
    VALUES ('article:' || p_article_id, 'article_status_change', p_actor, v_from, p_to_status,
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
        'public.set_word_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT)',
        'public.set_article_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT)']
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
