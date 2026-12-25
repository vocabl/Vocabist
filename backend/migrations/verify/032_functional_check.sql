-- Functional verification for migration 032 (always rolls back)
BEGIN;

INSERT INTO public.tts_cache (key, audio, object_key, format, voice, byte_size, sha256)
VALUES (
    'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
    NULL,
    'tts/test/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.mp3',
    'mp3',
    'Magpie-Multilingual.EN-US.Sofia',
    1234,
    'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.tts_cache
        WHERE key = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
          AND audio IS NULL
          AND format = 'mp3'
    ) THEN
        RAISE EXCEPTION '032 check failed: R2 metadata row missing';
    END IF;
END
$$;

SELECT 'M032_FUNCTIONAL_OK' AS result;

ROLLBACK;
