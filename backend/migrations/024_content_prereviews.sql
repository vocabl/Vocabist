-- ============================================================
-- MIGRATION 024: Editorial pre-reviews (NVIDIA, through the AI Gateway)
-- Project  : Vocabist -> Supabase
-- Purpose  : Store each AI pre-review of a word, article, scenario or comparison
--            APART from the content: checks, issues, suggested corrections, model and
--            time. A pre-review never edits, approves or publishes content; an editor
--            compares original and suggestion and accepts changes through the audited
--            edit path. One row per (subject, content hash, prompt version), so a
--            repeated run on unchanged content is skipped (resumable, no repeat calls).
-- Safety   : Additive (one table). No existing row is read or changed. Safe to run
--            more than once.
-- Depends  : 018 (content_audit_log; accepted suggestions are audited there)
-- Run via  : Supabase SQL editor, BEFORE deploying the API release that serves
--            /api/admin/prereview/*. Without it those routes answer 503 and nothing
--            else changes.
-- Rollback : roll the API back first; the table can stay (the old API ignores it) or
--            be dropped.
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.content_audit_log') IS NULL THEN
        RAISE EXCEPTION 'migration 024: run 018 first (public.content_audit_log is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.content_prereviews (
    id             BIGSERIAL   PRIMARY KEY,
    subject        TEXT        NOT NULL CHECK (subject ~ '^(word|article|scenario|comparison):[^\s]{1,200}$'),
    content_hash   TEXT        NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    prompt_version TEXT        NOT NULL CHECK (length(prompt_version) BETWEEN 1 AND 20),
    outcome        TEXT        NOT NULL CHECK (outcome IN ('ready_for_human_review', 'needs_correction',
                                                           'uncertain', 'blocked')),
    provider       TEXT        NOT NULL CHECK (length(provider) BETWEEN 1 AND 40),
    model          TEXT        NOT NULL CHECK (length(model) BETWEEN 1 AND 120),
    result         JSONB       NOT NULL CHECK (jsonb_typeof(result) = 'object'),
    created_by     TEXT        CHECK (created_by IS NULL OR length(created_by) <= 200),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT content_prereviews_once UNIQUE (subject, content_hash, prompt_version)
);
COMMENT ON TABLE public.content_prereviews IS
    'AI editorial pre-reviews (migration 024). Advice for a human editor: never approval, never publishing.';
CREATE INDEX IF NOT EXISTS content_prereviews_subject_idx ON public.content_prereviews (subject, created_at DESC);
CREATE INDEX IF NOT EXISTS content_prereviews_outcome_idx ON public.content_prereviews (outcome, created_at DESC);
ALTER TABLE public.content_prereviews ENABLE ROW LEVEL SECURITY;   -- no policies: API (service_role) only

DO $$
BEGIN
    EXECUTE 'REVOKE ALL ON public.content_prereviews FROM PUBLIC';
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON public.content_prereviews FROM anon';
        EXECUTE 'REVOKE ALL ON SEQUENCE public.content_prereviews_id_seq FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON public.content_prereviews FROM authenticated';
        EXECUTE 'REVOKE ALL ON SEQUENCE public.content_prereviews_id_seq FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        -- append-only for the API: Supabase's default privileges would also give UPDATE/DELETE
        EXECUTE 'REVOKE ALL ON public.content_prereviews FROM service_role';
        EXECUTE 'GRANT SELECT, INSERT ON public.content_prereviews TO service_role';
        EXECUTE 'GRANT USAGE, SELECT ON SEQUENCE public.content_prereviews_id_seq TO service_role';
    END IF;
END
$$;
