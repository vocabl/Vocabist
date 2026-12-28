-- Functional verification for migration 031 (always rolls back)
BEGIN;

DO $$
DECLARE
    v_res JSONB;
    v_purge JSONB;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'users' AND column_name = 'email_verified'
    ) THEN
        RAISE EXCEPTION '031 check failed: users.email_verified missing';
    END IF;

    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.rate_limit_counters'::regclass) THEN
        RAISE EXCEPTION '031 check failed: RLS disabled on rate_limit_counters';
    END IF;

    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.email_verification_tokens'::regclass) THEN
        RAISE EXCEPTION '031 check failed: RLS disabled on email_verification_tokens';
    END IF;

    v_res := public.rate_limit_hit('__test_key_031__', 2, 60, 1);
    IF (v_res->>'allowed')::BOOLEAN IS NOT TRUE THEN
        RAISE EXCEPTION '031 check failed: first rate_limit_hit should be allowed';
    END IF;

    v_res := public.rate_limit_hit('__test_key_031__', 2, 60, 2);
    IF (v_res->>'allowed')::BOOLEAN IS NOT FALSE THEN
        RAISE EXCEPTION '031 check failed: third hit should exceed limit 2';
    END IF;

    v_purge := public.purge_expired_security_rows();
    IF v_purge IS NULL THEN
        RAISE EXCEPTION '031 check failed: purge_expired_security_rows returned null';
    END IF;
END
$$;

SELECT 'M031_FUNCTIONAL_OK' AS result;

ROLLBACK;
