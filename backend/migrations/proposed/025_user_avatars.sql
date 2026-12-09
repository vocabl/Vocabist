-- ============================================================
-- MIGRATION 025 (PROPOSED, needs owner approval): profile photos
-- Project  : Vocabist -> Supabase
-- Purpose  : One profile photo per account, stored in the database next to the account (not
--            in Supabase Storage, which this project does not use and which database backups
--            do not cover). The API resizes nothing: the app sends a square JPEG/PNG/WebP of
--            at most 1024 px and 300 KB, the API checks the bytes and stores them, and serves
--            them only to the signed-in owner (GET /api/profile/avatar). No other account,
--            no anon/authenticated role and no public URL can read a photo.
-- Safety   : Additive (one table). No existing row is read or changed. Safe to run more than
--            once. Rows go with the account (ON DELETE CASCADE).
-- Depends  : 003 (users)
-- Run via  : Supabase SQL editor (one transaction), after owner approval. Kept outside the
--            reviewed production sequence (tools/prod_migrate.py) until the owner adds it.
--            Without it the API answers 503 "Profile photos are not available yet" on the
--            photo routes and nothing else changes.
-- Rollback : roll the API back first; the table can stay or be dropped.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.user_avatars (
    user_id      TEXT        PRIMARY KEY REFERENCES public.users(user_id) ON DELETE CASCADE,
    content_type TEXT        NOT NULL CHECK (content_type IN ('image/jpeg', 'image/png', 'image/webp')),
    image        BYTEA       NOT NULL,
    byte_size    INTEGER     NOT NULL CHECK (byte_size > 0 AND byte_size <= 307200),
    width        INTEGER     NOT NULL CHECK (width BETWEEN 64 AND 1024),
    height       INTEGER     NOT NULL CHECK (height BETWEEN 64 AND 1024),
    sha256       TEXT        NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE public.user_avatars IS
    'Profile photos (migration 025). Read and written only by the API (service_role), each row only for its owner.';
ALTER TABLE public.user_avatars ENABLE ROW LEVEL SECURITY;   -- no policies: API (service_role) only

DO $$
BEGIN
    EXECUTE 'REVOKE ALL ON public.user_avatars FROM PUBLIC';
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON public.user_avatars FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON public.user_avatars FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'REVOKE ALL ON public.user_avatars FROM service_role';
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON public.user_avatars TO service_role';
    END IF;
END
$$;
