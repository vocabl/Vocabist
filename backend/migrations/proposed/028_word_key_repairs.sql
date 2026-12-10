-- ============================================================
-- MIGRATION 028 (PROPOSED, needs owner approval): backup table for Unicode word-key repairs
-- Project  : Vocabist -> Supabase
-- Purpose  : Until the Unicode fix, normalize_headword dropped every non-ASCII letter and
--            ingest stored that key as the headword: 'résumé' was saved as 'rsum', 'naïve'
--            collided with 'nave', and a curated 'café' got canonical_key 'caf'.
--            tools/word_key_repair.py audits the stored words (read-only), proposes repairs
--            and, only when explicitly run with a confirmation, applies them in one
--            transaction. Every changed value is first copied into this table, so each
--            repair batch can be reverted exactly (word_key_repair.py rollback).
-- Safety   : Additive (one table). This migration changes no word. Safe to run more than once.
-- Depends  : 002 (words)
-- Run via  : Supabase SQL editor (one transaction), after owner approval. Outside the
--            reviewed production sequence (tools/prod_migrate.py).
-- Rollback : proposed/028_word_key_repairs_rollback.sql (refuses while a repair is applied
--            and not reverted).
-- ============================================================

CREATE TABLE IF NOT EXISTS public.word_key_repairs (
    id                BIGSERIAL   PRIMARY KEY,
    batch_id          TEXT        NOT NULL CHECK (batch_id ~ '^wkr_[0-9a-f]{12}$'),
    word_id           TEXT        NOT NULL,
    reason            TEXT        NOT NULL CHECK (reason IN ('restore_accents', 'rekey')),
    old_headword      TEXT        NOT NULL,
    old_canonical_key TEXT        NOT NULL,
    new_headword      TEXT        NOT NULL,
    new_canonical_key TEXT        NOT NULL,
    applied_by        TEXT        NOT NULL,
    applied_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    reverted_at       TIMESTAMPTZ,
    UNIQUE (batch_id, word_id)
);
COMMENT ON TABLE public.word_key_repairs IS
    'Before/after values of every headword / canonical_key repair (migration 028); used to revert a batch.';
CREATE INDEX IF NOT EXISTS word_key_repairs_word ON public.word_key_repairs (word_id);
ALTER TABLE public.word_key_repairs ENABLE ROW LEVEL SECURITY;      -- no policies: server only

DO $$
BEGIN
    EXECUTE 'REVOKE ALL ON public.word_key_repairs FROM PUBLIC';
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON public.word_key_repairs FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON public.word_key_repairs FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'REVOKE ALL ON public.word_key_repairs FROM service_role';
        EXECUTE 'GRANT SELECT ON public.word_key_repairs TO service_role';
    END IF;
    EXECUTE 'REVOKE ALL ON SEQUENCE public.word_key_repairs_id_seq FROM PUBLIC';
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON SEQUENCE public.word_key_repairs_id_seq FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON SEQUENCE public.word_key_repairs_id_seq FROM authenticated';
    END IF;
END
$$;
