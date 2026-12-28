-- ============================================================
-- MIGRATION 043 (PROPOSED): Harden public.increment_user_xp
-- Project  : Vocabist -> Supabase (STAGING ONLY until owner approval)
-- Purpose  : Security & integrity hardening of existing production RPC
--            public.increment_user_xp(p_user_id text, p_amount integer)
--            WITHOUT changing its signature or JSON response contract.
--
-- Findings addressed:
--   1. Pins SECURITY DEFINER search_path to pg_catalog (all objects schema-qualified).
--   2. Revokes EXECUTE from PUBLIC, anon, and authenticated; grants EXECUTE only
--      to service_role (administrative ownership remains with function owner).
--   3. Validates p_user_id (non-null, non-blank) and p_amount (1..1000, matching
--      the repository's established XP ceiling in Migrations 013 & 017).
--   4. Explicitly rejects missing public.users rows (ERRCODE P0002) and prevents
--      32-bit INTEGER overflow on both public.users.xp and public.profiles.xp
--      (ERRCODE 22003) before updating either table.
--   5. Serialises concurrent updates per user via FOR UPDATE locking so neither
--      users.xp nor profiles.xp can silently lose updates or drift atomically.
--   6. Preserves existing behaviour for lazy profiles: returns profile_xp: null
--      when no public.profiles row exists; never silently creates a profile.
--
-- Idempotency note:
--   This 2-argument RPC cannot accept an event/attempt ID without breaking its
--   existing signature. Durable idempotency for learning answers is already
--   enforced by record_answer / record_session_answer (Migrations 013 & 017)
--   via p_attempt_id. Games, Offline Sync, and Social XP remain deferred.
--
-- Safety   : STAGING ONLY. Do NOT apply to production without owner sign-off.
-- Depends  : 003 (public.users, public.profiles)
-- Rollback : backend/migrations/proposed/043_harden_increment_user_xp_rollback.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'migration 043: public.users is missing (apply 003 first)'
            USING ERRCODE = '55000';
    END IF;
    IF to_regclass('public.profiles') IS NULL THEN
        RAISE EXCEPTION 'migration 043: public.profiles is missing (apply 003 first)'
            USING ERRCODE = '55000';
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION public.increment_user_xp(
    p_user_id text,
    p_amount  integer
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    v_user_xp    integer;
    v_profile_xp integer;
    v_max_int    constant integer := 2147483647;
    v_max_award  constant integer := 1000;
BEGIN
    -- 1. Strict input validation (zero DB mutations on invalid input)
    IF p_user_id IS NULL OR pg_catalog.btrim(p_user_id) = '' THEN
        RAISE EXCEPTION 'increment_user_xp: p_user_id is required'
            USING ERRCODE = '22023';
    END IF;

    IF p_amount IS NULL OR p_amount <= 0 OR p_amount > v_max_award THEN
        RAISE EXCEPTION 'increment_user_xp: p_amount % is outside allowed range (1..%)',
            p_amount, v_max_award
            USING ERRCODE = '22023';
    END IF;

    -- 2. Lock users row first to serialise concurrent increments per user
    SELECT u.xp
      INTO v_user_xp
      FROM public.users AS u
     WHERE u.user_id = p_user_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'increment_user_xp: user not found'
            USING ERRCODE = 'P0002';
    END IF;

    IF v_user_xp > v_max_int - p_amount THEN
        RAISE EXCEPTION 'increment_user_xp: users.xp integer overflow'
            USING ERRCODE = '22003';
    END IF;

    -- 3. Lock optional profiles row (lazy creation preserved; NULL if absent)
    SELECT p.xp
      INTO v_profile_xp
      FROM public.profiles AS p
     WHERE p.user_id = p_user_id
       FOR UPDATE;

    IF FOUND AND v_profile_xp > v_max_int - p_amount THEN
        RAISE EXCEPTION 'increment_user_xp: profiles.xp integer overflow'
            USING ERRCODE = '22003';
    END IF;

    -- 4. Atomic updates (both commit or both roll back)
    UPDATE public.users AS u
       SET xp = u.xp + p_amount
     WHERE u.user_id = p_user_id
     RETURNING u.xp INTO v_user_xp;

    UPDATE public.profiles AS p
       SET xp = p.xp + p_amount
     WHERE p.user_id = p_user_id
     RETURNING p.xp INTO v_profile_xp;

    IF NOT FOUND THEN
        v_profile_xp := NULL;
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'ok',         true,
        'user_xp',    v_user_xp,
        'profile_xp', v_profile_xp
    );
END;
$$;

-- Restrict EXECUTE strictly to trusted backend service_role (owner retains admin access)
REVOKE ALL ON FUNCTION public.increment_user_xp(text, integer) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON FUNCTION public.increment_user_xp(text, integer) FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON FUNCTION public.increment_user_xp(text, integer) FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT EXECUTE ON FUNCTION public.increment_user_xp(text, integer) TO service_role;
    END IF;
END
$$;

COMMENT ON FUNCTION public.increment_user_xp(text, integer) IS
    'Hardened atomic XP increment (service_role only). Validates p_amount in 1..1000, prevents int32 overflow, preserves profile_xp: null when profile row is absent.';
