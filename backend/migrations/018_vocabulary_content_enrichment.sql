-- ============================================================
-- MIGRATION 018: Vocabulary content enrichment and an audited publish workflow
-- Project  : Vocabist -> Supabase
-- Purpose  : * words.collocations (common word partners, e.g. "make a decision").
--            * content_audit_log: every status change of a word (who, when, from,
--              to, reason, the quality report it passed).
--            * public.set_word_status: the status change and its audit row in one
--              transaction, refused when the word changed status meanwhile.
-- Safety   : Additive (one defaulted column, one table, one function). No word
--            changes status here; REVIEW words stay REVIEW (publishing is an editor
--            decision through the admin API, which applies content_quality.py).
--            Safe to run more than once.
-- Depends  : 002 (words)
-- Run via  : Supabase Dashboard -> SQL Editor, BEFORE deploying the API release that
--            writes collocations or calls set_word_status (docs/CONTENT_QUALITY.md).
-- Rollback : roll the API back first; the column and table can stay. Do not drop the
--            audit table while that release runs.
-- ============================================================

ALTER TABLE public.words ADD COLUMN IF NOT EXISTS collocations JSONB NOT NULL DEFAULT '[]'::jsonb;
COMMENT ON COLUMN public.words.collocations IS
    'Common word partners as short phrases containing the word, e.g. ["make a decision"]. content_quality.py.';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'words_collocations_array') THEN
        ALTER TABLE public.words ADD CONSTRAINT words_collocations_array
            CHECK (jsonb_typeof(collocations) = 'array' AND jsonb_array_length(collocations) <= 40);
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.content_audit_log (
    id           BIGSERIAL   PRIMARY KEY,
    word_id      TEXT        NOT NULL,                -- kept if the word is later deleted
    action       TEXT        NOT NULL CHECK (action ~ '^[a-z_]{3,40}$'),
    actor        TEXT        NOT NULL CHECK (length(actor) BETWEEN 1 AND 200),
    from_status  TEXT,
    to_status    TEXT,
    reason       TEXT        CHECK (reason IS NULL OR length(reason) <= 500),
    details      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS content_audit_word_idx ON public.content_audit_log (word_id, created_at DESC);
ALTER TABLE public.content_audit_log ENABLE ROW LEVEL SECURITY;    -- no policies: API (service_role) only
REVOKE ALL ON public.content_audit_log FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON public.content_audit_log FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON public.content_audit_log FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT SELECT, INSERT ON public.content_audit_log TO service_role';
        EXECUTE 'GRANT USAGE ON SEQUENCE public.content_audit_log_id_seq TO service_role';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- set_word_status: lock the word, check it is still in p_expected_status (NULL = any),
-- change it, write the audit row. Returns {status: changed|unchanged|conflict|not_found}.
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
    v_from TEXT;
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
    GET DIAGNOSTICS v_rows = ROW_COUNT;     -- (SELECT ... INTO leaves variables NULL, not FALSE, when no row)
    IF v_rows = 0 THEN
        RETURN jsonb_build_object('status', 'not_found');
    END IF;
    IF p_expected_status IS NOT NULL AND v_from IS DISTINCT FROM p_expected_status THEN
        RETURN jsonb_build_object('status', 'conflict', 'current', v_from);
    END IF;
    IF v_from = p_to_status THEN
        RETURN jsonb_build_object('status', 'unchanged', 'current', v_from);
    END IF;
    UPDATE public.words SET status = p_to_status, updated_at = now() WHERE id = p_word_id;
    INSERT INTO public.content_audit_log (word_id, action, actor, from_status, to_status, reason, details)
    VALUES (p_word_id, 'status_change', p_actor, v_from, p_to_status, left(p_reason, 500),
            COALESCE(p_details, '{}'::jsonb))
    RETURNING id INTO v_audit;
    RETURN jsonb_build_object('status', 'changed', 'from', v_from, 'to', p_to_status, 'audit_id', v_audit);
END;
$$;

DO $$
DECLARE
    f TEXT := 'public.set_word_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT)';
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
