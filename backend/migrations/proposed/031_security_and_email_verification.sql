-- ============================================================
-- MIGRATION 031: Security hardening & email verification
-- Project  : Vocabist -> Supabase
-- Purpose  : 1. users.email_verified / email_verified_at + email_verification_tokens
--            2. rate_limit_counters + rate_limit_hit() (shared cross-restart limits)
--            3. purge_expired_security_rows()
-- Note on increment_user_xp:
--   Production already has public.increment_user_xp, which was created outside
--   the repository migration files. Per Mission 03 rules, increment_user_xp is NOT
--   redefined here until its authoritative live definition is extracted and verified
--   via the owner-controlled backup dump.
-- Safety   : Additive. RLS enabled with zero client policies (service_role only).
-- Depends  : 003 (users, user_sessions), 010 (password_reset_tokens)
-- Rollback : backend/migrations/proposed/031_security_and_email_verification_rollback.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.password_reset_tokens') IS NULL THEN
        RAISE EXCEPTION 'migration 031: run 010 first (public.password_reset_tokens is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 031a. users: email verification state
-- ------------------------------------------------------------
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS email_verified    BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ;

-- Accounts created by Google sign-in have no password and were verified by Google.
UPDATE public.users
   SET email_verified = TRUE,
       email_verified_at = COALESCE(email_verified_at, now())
 WHERE password_hash IS NULL
   AND email_verified = FALSE;

-- ------------------------------------------------------------
-- 031b. email_verification_tokens
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.email_verification_tokens (
    id          BIGSERIAL   PRIMARY KEY,
    token_hash  TEXT        NOT NULL UNIQUE,
    user_id     TEXT        NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    email       TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS email_verification_tokens_user_idx    ON public.email_verification_tokens (user_id);
CREATE INDEX IF NOT EXISTS email_verification_tokens_expires_idx ON public.email_verification_tokens (expires_at);

-- ------------------------------------------------------------
-- 031c. rate_limit_counters + rate_limit_hit()
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.rate_limit_counters (
    key          TEXT        NOT NULL CHECK (length(key) BETWEEN 1 AND 200),
    window_start TIMESTAMPTZ NOT NULL,
    hits         INTEGER     NOT NULL DEFAULT 0 CHECK (hits >= 0),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (key, window_start)
);

CREATE INDEX IF NOT EXISTS rate_limit_counters_window_idx ON public.rate_limit_counters (window_start);

CREATE OR REPLACE FUNCTION public.rate_limit_hit(
    p_key TEXT, p_limit INTEGER, p_window_s INTEGER, p_cost INTEGER DEFAULT 1)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_now   TIMESTAMPTZ := clock_timestamp();
    v_start TIMESTAMPTZ;
    v_end   TIMESTAMPTZ;
    v_hits  INTEGER;
BEGIN
    IF p_key IS NULL OR length(p_key) NOT BETWEEN 1 AND 200 THEN
        RAISE EXCEPTION 'rate_limit_hit: invalid key' USING ERRCODE = '22023';
    END IF;
    IF p_limit IS NULL OR p_limit < 1 OR p_window_s IS NULL OR p_window_s NOT BETWEEN 1 AND 604800 THEN
        RAISE EXCEPTION 'rate_limit_hit: invalid limit or window' USING ERRCODE = '22023';
    END IF;
    IF p_cost IS NULL OR p_cost NOT BETWEEN -1000 AND 1000 THEN
        RAISE EXCEPTION 'rate_limit_hit: invalid cost' USING ERRCODE = '22023';
    END IF;
    v_start := to_timestamp(floor(extract(epoch FROM v_now) / p_window_s) * p_window_s);
    v_end   := v_start + make_interval(secs => p_window_s);

    IF p_cost = 0 THEN
        SELECT hits INTO v_hits FROM public.rate_limit_counters WHERE key = p_key AND window_start = v_start;
        v_hits := COALESCE(v_hits, 0);
    ELSE
        INSERT INTO public.rate_limit_counters AS c (key, window_start, hits)
        VALUES (p_key, v_start, GREATEST(p_cost, 0))
        ON CONFLICT (key, window_start)
        DO UPDATE SET hits = GREATEST(c.hits + p_cost, 0), updated_at = now()
        RETURNING c.hits INTO v_hits;
    END IF;

    RETURN jsonb_build_object(
        'allowed',     v_hits <= p_limit,
        'hits',        v_hits,
        'limit',       p_limit,
        'retry_after', GREATEST(1, ceil(extract(epoch FROM (v_end - v_now)))::INTEGER),
        'resets_at',   v_end);
END;
$$;

-- ------------------------------------------------------------
-- 031d. purge_expired_security_rows()
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.purge_expired_security_rows()
RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    n_sessions INTEGER; n_resets INTEGER; n_verify INTEGER; n_counters INTEGER;
BEGIN
    DELETE FROM public.user_sessions WHERE expires_at < now();
    GET DIAGNOSTICS n_sessions = ROW_COUNT;
    DELETE FROM public.password_reset_tokens WHERE expires_at < now() - interval '1 day';
    GET DIAGNOSTICS n_resets = ROW_COUNT;
    DELETE FROM public.email_verification_tokens WHERE expires_at < now() - interval '1 day';
    GET DIAGNOSTICS n_verify = ROW_COUNT;
    DELETE FROM public.rate_limit_counters WHERE window_start < now() - interval '8 days';
    GET DIAGNOSTICS n_counters = ROW_COUNT;
    RETURN jsonb_build_object(
        'sessions', n_sessions,
        'reset_tokens', n_resets,
        'verification_tokens', n_verify,
        'counters', n_counters
    );
END;
$$;

-- ------------------------------------------------------------
-- 031e. RLS & least-privilege grants (service_role only)
-- ------------------------------------------------------------
ALTER TABLE public.rate_limit_counters       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.email_verification_tokens ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE
    t TEXT;
    f TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['public.rate_limit_counters', 'public.email_verification_tokens'] LOOP
        EXECUTE 'REVOKE ALL ON ' || t || ' FROM PUBLIC';
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM anon';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM authenticated';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE 'REVOKE ALL ON ' || t || ' FROM service_role';
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON ' || t || ' TO service_role';
        END IF;
    END LOOP;

    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role';
    END IF;

    FOREACH f IN ARRAY ARRAY[
        'public.rate_limit_hit(TEXT, INTEGER, INTEGER, INTEGER)',
        'public.purge_expired_security_rows()']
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
