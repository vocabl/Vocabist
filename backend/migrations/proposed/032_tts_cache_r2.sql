-- ============================================================
-- MIGRATION 032: TTS cache external object storage (Cloudflare R2)
-- Project  : Vocabist -> Supabase
-- Purpose  : Allow tts_cache rows to store compressed MP3/Opus metadata
--            pointing to Cloudflare R2 (object_key) without storing large
--            WAV BYTEA blobs in PostgreSQL, while keeping full backward
--            compatibility for existing audio BYTEA rows.
-- Safety   : Additive + drops NOT NULL on tts_cache.audio only.
--            Existing rows and RLS (019) are preserved unchanged.
-- Depends  : 005 (tts_cache), 019 (RLS)
-- Rollback : backend/migrations/proposed/032_tts_cache_r2_rollback.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.tts_cache') IS NULL THEN
        RAISE EXCEPTION 'migration 032: run 005 first (public.tts_cache is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

ALTER TABLE public.tts_cache ALTER COLUMN audio DROP NOT NULL;

ALTER TABLE public.tts_cache ADD COLUMN IF NOT EXISTS object_key TEXT;
ALTER TABLE public.tts_cache ADD COLUMN IF NOT EXISTS format     TEXT NOT NULL DEFAULT 'wav';
ALTER TABLE public.tts_cache ADD COLUMN IF NOT EXISTS voice      TEXT;
ALTER TABLE public.tts_cache ADD COLUMN IF NOT EXISTS byte_size  INTEGER;
ALTER TABLE public.tts_cache ADD COLUMN IF NOT EXISTS sha256     TEXT;

CREATE INDEX IF NOT EXISTS tts_cache_object_key_idx
    ON public.tts_cache (object_key)
    WHERE object_key IS NOT NULL;
