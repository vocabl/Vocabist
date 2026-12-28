-- ============================================================
-- Functional & Security Verification for Migration 043
-- Tests:
--   1. Signature, return type, SECURITY DEFINER, pinned search_path=pg_catalog
--   2. Role ACLs: PUBLIC/anon/authenticated DENIED; service_role ALLOWED
--   3. Input validation: NULL/empty user_id, missing user, NULL/negative/zero/>1000 amount
--   4. Integer overflow protection on both users.xp and profiles.xp (atomic rollback)
--   5. Valid increment with existing profile and with missing profile (profile_xp = null)
--   6. Clean rollback of all synthetic test rows (uses exception block / delete)
-- ============================================================

DO $$
DECLARE
    v_oid        oid;
    v_prosecdef  boolean;
    v_proconfig  text[];
    v_ret_type   text;
    v_res        jsonb;
    v_u          text := 'user_verify043_with_profile';
    v_u_noprof   text := 'user_verify043_no_profile';
    v_caught     boolean;
    v_uxp        integer;
    v_pxp        integer;
BEGIN
    v_oid := to_regprocedure('public.increment_user_xp(text,integer)');
    IF v_oid IS NULL THEN
        RAISE EXCEPTION '043 check FAIL: function signature public.increment_user_xp(text,integer) missing';
    END IF;

    SELECT p.prosecdef, p.proconfig, pg_get_function_result(p.oid)
      INTO v_prosecdef, v_proconfig, v_ret_type
      FROM pg_proc p WHERE p.oid = v_oid;

    IF NOT v_prosecdef THEN
        RAISE EXCEPTION '043 check FAIL: expected SECURITY DEFINER';
    END IF;
    IF v_ret_type <> 'jsonb' THEN
        RAISE EXCEPTION '043 check FAIL: expected return type jsonb, got %', v_ret_type;
    END IF;
    IF v_proconfig IS NULL OR NOT ('search_path=pg_catalog' = ANY(v_proconfig)) THEN
        RAISE EXCEPTION '043 check FAIL: search_path=pg_catalog not pinned (got %)', v_proconfig;
    END IF;

    -- ACL checks
    IF has_function_privilege('public', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '043 check FAIL: PUBLIC still has EXECUTE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
       AND has_function_privilege('anon', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '043 check FAIL: anon still has EXECUTE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated')
       AND has_function_privilege('authenticated', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '043 check FAIL: authenticated still has EXECUTE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role')
       AND NOT has_function_privilege('service_role', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '043 check FAIL: service_role missing EXECUTE';
    END IF;

    -- Clean any leftover fixtures
    DELETE FROM public.users WHERE user_id IN (v_u, v_u_noprof);

    INSERT INTO public.users (user_id, email, xp) VALUES
        (v_u,        'verify043_a@example.invalid', 100),
        (v_u_noprof, 'verify043_b@example.invalid', 50);
    INSERT INTO public.profiles (user_id, xp) VALUES (v_u, 100);

    -- Input validation: NULL user_id
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp(NULL, 10); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: NULL user_id not rejected'; END IF;

    -- Input validation: empty / whitespace user_id
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp('   ', 10); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: blank user_id not rejected'; END IF;

    -- Input validation: missing user
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp('user_does_not_exist_043', 10); EXCEPTION WHEN SQLSTATE 'P0002' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: missing user not rejected'; END IF;

    -- Input validation: NULL amount
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp(v_u, NULL); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: NULL amount not rejected'; END IF;

    -- Input validation: negative amount
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp(v_u, -5); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: negative amount not rejected'; END IF;

    -- Input validation: zero amount
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp(v_u, 0); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: zero amount not rejected'; END IF;

    -- Input validation: above ceiling (>1000)
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp(v_u, 1001); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: amount 1001 not rejected'; END IF;

    -- Valid increment with profile
    v_res := public.increment_user_xp(v_u, 10);
    IF (v_res->>'ok')::boolean IS NOT TRUE OR (v_res->>'user_xp')::int <> 110 OR (v_res->>'profile_xp')::int <> 110 THEN
        RAISE EXCEPTION '043 check FAIL: unexpected valid result %', v_res;
    END IF;

    -- Valid increment without profile (returns profile_xp: null)
    v_res := public.increment_user_xp(v_u_noprof, 2);
    IF (v_res->>'ok')::boolean IS NOT TRUE OR (v_res->>'user_xp')::int <> 52 OR v_res->'profile_xp' <> 'null'::jsonb THEN
        RAISE EXCEPTION '043 check FAIL: unexpected no-profile result %', v_res;
    END IF;

    -- Overflow on profiles.xp must roll back and leave users.xp unchanged
    UPDATE public.users    SET xp = 100        WHERE user_id = v_u;
    UPDATE public.profiles SET xp = 2147483645 WHERE user_id = v_u;
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp(v_u, 10); EXCEPTION WHEN SQLSTATE '22003' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: profiles.xp overflow not rejected'; END IF;
    SELECT xp INTO v_uxp FROM public.users WHERE user_id = v_u;
    SELECT xp INTO v_pxp FROM public.profiles WHERE user_id = v_u;
    IF v_uxp <> 100 OR v_pxp <> 2147483645 THEN
        RAISE EXCEPTION '043 check FAIL: overflow mutated rows (users.xp=%, profiles.xp=%)', v_uxp, v_pxp;
    END IF;

    -- Overflow on users.xp must reject without mutating profiles.xp
    UPDATE public.users    SET xp = 2147483645 WHERE user_id = v_u;
    UPDATE public.profiles SET xp = 100        WHERE user_id = v_u;
    v_caught := false;
    BEGIN PERFORM public.increment_user_xp(v_u, 10); EXCEPTION WHEN SQLSTATE '22003' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '043 check FAIL: users.xp overflow not rejected'; END IF;
    SELECT xp INTO v_uxp FROM public.users WHERE user_id = v_u;
    SELECT xp INTO v_pxp FROM public.profiles WHERE user_id = v_u;
    IF v_uxp <> 2147483645 OR v_pxp <> 100 THEN
        RAISE EXCEPTION '043 check FAIL: users overflow mutated rows (users.xp=%, profiles.xp=%)', v_uxp, v_pxp;
    END IF;

    -- Cleanup
    DELETE FROM public.users WHERE user_id IN (v_u, v_u_noprof);
    RAISE NOTICE 'Migration 043 functional & security verification PASSED';
END
$$;
