-- Rollback for migration 032.
-- Refuses to restore NOT NULL on tts_cache.audio if any R2-only rows (audio IS NULL) exist;
-- backfill or delete R2-only metadata rows before rolling back NOT NULL.
DO $$
DECLARE
    n_null INTEGER;
BEGIN
    SELECT count(*) INTO n_null FROM public.tts_cache WHERE audio IS NULL;
    IF n_null > 0 THEN
        RAISE EXCEPTION 'rollback 032 refused: % tts_cache rows have audio IS NULL', n_null;
    END IF;
END
$$;

DROP INDEX IF EXISTS public.tts_cache_object_key_idx;
ALTER TABLE public.tts_cache ALTER COLUMN audio SET NOT NULL;
ALTER TABLE public.tts_cache DROP COLUMN IF EXISTS object_key;
ALTER TABLE public.tts_cache DROP COLUMN IF EXISTS format;
ALTER TABLE public.tts_cache DROP COLUMN IF EXISTS voice;
ALTER TABLE public.tts_cache DROP COLUMN IF EXISTS byte_size;
ALTER TABLE public.tts_cache DROP COLUMN IF EXISTS sha256;
