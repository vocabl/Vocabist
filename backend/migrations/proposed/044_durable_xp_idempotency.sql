-- ============================================================
-- MIGRATION 044 (PROPOSED): Durable XP Award Idempotency
-- Project  : Vocabist -> Supabase (STAGING/PROD ONLY WITH OWNER APPROVAL)
-- Purpose  : Eliminate in-memory-only _RECENT_ATTEMPTS reliance for
--            non-atomic learning-answer fallback XP awards by persisting
--            attempt_id uniqueness and award results in PostgreSQL.
--
-- Design:
--   1. Table public.xp_award_ledger (attempt_id PK, user_id, amount, result, created_at)
--      with RLS enabled and zero client policies (service_role only).
--   2. RPC public.award_xp_idempotent(p_attempt_id text, p_user_id text, p_amount integer)
--      (SECURITY DEFINER, SET search_path = pg_catalog, service_role only) that:
--      - Serialises concurrent requests per attempt_id via pg_advisory_xact_lock.
--      - Returns the original recorded result (with duplicate=true, xp_gain=0) on retry.
--      - Rejects reuse of the same attempt_id with a different user_id or amount (22023).
--      - Delegates first-time XP increment to hardened public.increment_user_xp (043)
--        so ledger insertion and users.xp/profiles.xp update commit or roll back atomically.
--   3. Retention helper public.purge_expired_xp_award_ledger(p_retain_days integer DEFAULT 90).
--
-- Safety   : Additive. Does NOT alter public.increment_user_xp(text, integer) signature,
--            does NOT modify FSRS-6 scheduling/mastery, and does NOT enable Games/Social/Offline XP.
-- Depends  : 003 (public.users, public.profiles), 043 (hardened public.increment_user_xp)
-- Rollback : backend/migrations/proposed/044_durable_xp_idempotency_rollback.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'migration 044: public.users is missing (apply 003 first)'
            USING ERRCODE = '55000';
    END IF;
    IF to_regprocedure('public.increment_user_xp(text,integer)') IS NULL THEN
        RAISE EXCEPTION 'migration 044: public.increment_user_xp(text,integer) is missing (apply 043 first)'
            USING ERRCODE = '55000';
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.xp_award_ledger (
    attempt_id  TEXT        PRIMARY KEY,
    user_id     TEXT        NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    amount      INTEGER     NOT NULL CHECK (amount BETWEEN 1 AND 1000),
    result      JSONB       NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_xp_award_ledger_user_created
    ON public.xp_award_ledger (user_id, created_at DESC);

ALTER TABLE public.xp_award_ledger ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.xp_award_ledger FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE public.xp_award_ledger FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE public.xp_award_ledger FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.xp_award_ledger TO service_role;
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION public.award_xp_idempotent(
    p_attempt_id text,
    p_user_id    text,
    p_amount     integer
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    v_existing record;
    v_award    jsonb;
    v_result   jsonb;
BEGIN
    IF p_attempt_id IS NULL OR pg_catalog.btrim(p_attempt_id) = '' OR pg_catalog.char_length(p_attempt_id) > 128 THEN
        RAISE EXCEPTION 'award_xp_idempotent: invalid p_attempt_id'
            USING ERRCODE = '22023';
    END IF;

    IF p_user_id IS NULL OR pg_catalog.btrim(p_user_id) = '' THEN
        RAISE EXCEPTION 'award_xp_idempotent: p_user_id is required'
            USING ERRCODE = '22023';
    END IF;

    IF p_amount IS NULL OR p_amount <= 0 OR p_amount > 1000 THEN
        RAISE EXCEPTION 'award_xp_idempotent: p_amount % is outside allowed range (1..1000)', p_amount
            USING ERRCODE = '22023';
    END IF;

    -- Serialise concurrent requests sharing the same attempt_id across workers/instances.
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('vocabist.xp_attempt:' || p_attempt_id, 0)
    );

    SELECT l.user_id, l.amount, l.result
      INTO v_existing
      FROM public.xp_award_ledger AS l
     WHERE l.attempt_id = p_attempt_id;

    IF FOUND THEN
        IF v_existing.user_id <> p_user_id OR v_existing.amount <> p_amount THEN
            RAISE EXCEPTION 'award_xp_idempotent: attempt_id % already bound to different user or amount', p_attempt_id
                USING ERRCODE = '22023';
        END IF;

        RETURN v_existing.result || pg_catalog.jsonb_build_object(
            'duplicate', true,
            'xp_gain',   0
        );
    END IF;

    -- Delegate to hardened increment_user_xp (043); errors roll back the whole transaction.
    v_award := public.increment_user_xp(p_user_id, p_amount);

    v_result := v_award || pg_catalog.jsonb_build_object(
        'attempt_id', p_attempt_id,
        'xp_awarded', p_amount,
        'xp_gain',    p_amount,
        'duplicate',  false
    );

    INSERT INTO public.xp_award_ledger (attempt_id, user_id, amount, result)
    VALUES (p_attempt_id, p_user_id, p_amount, v_result);

    RETURN v_result;
END;
$$;

CREATE OR REPLACE FUNCTION public.purge_expired_xp_award_ledger(
    p_retain_days integer DEFAULT 90
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    v_deleted integer := 0;
BEGIN
    IF p_retain_days IS NULL OR p_retain_days < 7 THEN
        RAISE EXCEPTION 'purge_expired_xp_award_ledger: p_retain_days must be >= 7'
            USING ERRCODE = '22023';
    END IF;

    DELETE FROM public.xp_award_ledger
     WHERE created_at < pg_catalog.now() - pg_catalog.make_interval(days => p_retain_days);

    GET DIAGNOSTICS v_deleted = ROW_COUNT;
    RETURN v_deleted;
END;
$$;

REVOKE ALL ON FUNCTION public.award_xp_idempotent(text, text, integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.purge_expired_xp_award_ledger(integer) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON FUNCTION public.award_xp_idempotent(text, text, integer) FROM anon;
        REVOKE ALL ON FUNCTION public.purge_expired_xp_award_ledger(integer) FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON FUNCTION public.award_xp_idempotent(text, text, integer) FROM authenticated;
        REVOKE ALL ON FUNCTION public.purge_expired_xp_award_ledger(integer) FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT EXECUTE ON FUNCTION public.award_xp_idempotent(text, text, integer) TO service_role;
        GRANT EXECUTE ON FUNCTION public.purge_expired_xp_award_ledger(integer) TO service_role;
    END IF;
END
$$;

COMMENT ON TABLE public.xp_award_ledger IS
    'Durable per-attempt XP award ledger (service_role only). Prevents duplicate XP awards across retries, restarts, and multiple backend instances.';
COMMENT ON FUNCTION public.award_xp_idempotent(text, text, integer) IS
    'Idempotent atomic XP award (service_role only). Serialises by attempt_id, rejects mismatched user/amount, delegates increment to public.increment_user_xp.';
