-- ============================================================
-- ROLLBACK of proposed migration 030. Run in one transaction (psql -1), only after the API
-- release that uses 030 has been rolled back. It refuses (and changes nothing) while any row
-- uses the new objects: drafts must be archived and exported first, never silently dropped.
-- ============================================================
DO $$
BEGIN
    IF to_regclass('public.listening_exercises') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.listening_exercises) THEN
        RAISE EXCEPTION 'rollback 030: listening_exercises has rows; export them first' USING ERRCODE = '55000';
    END IF;
    IF to_regclass('public.pronunciation_drills') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.pronunciation_drills) THEN
        RAISE EXCEPTION 'rollback 030: pronunciation_drills has rows; export them first' USING ERRCODE = '55000';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'words'
               AND column_name = 'content_collection')
       AND EXISTS (SELECT 1 FROM public.words WHERE content_collection IS NOT NULL) THEN
        RAISE EXCEPTION 'rollback 030: words use content_collection; nothing changed' USING ERRCODE = '55000';
    END IF;
END
$$;

DROP FUNCTION IF EXISTS public.set_listening_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT);
DROP FUNCTION IF EXISTS public.set_drill_status(TEXT, TEXT, TEXT, TEXT, JSONB, TEXT);
DROP TABLE IF EXISTS public.listening_exercises;
DROP TABLE IF EXISTS public.pronunciation_drills;
DROP INDEX IF EXISTS public.words_collection_status;
ALTER TABLE public.words DROP CONSTRAINT IF EXISTS words_content_collection_check;
ALTER TABLE public.words DROP COLUMN IF EXISTS content_collection;
NOTIFY pgrst, 'reload schema';
