-- ============================================================
-- Functional & Security Verification for Migration 044
-- ============================================================

DO $$
DECLARE
    v_oid        oid;
    v_res1       jsonb;
    v_res2       jsonb;
    v_res3       jsonb;
    v_caught     boolean;
    v_uxp        integer;
    v_pxp        integer;
    v_u1         text := 'user_verify044_a';
    v_u2         text := 'user_verify044_b';
    v_cnt        integer;
BEGIN
    IF to_regclass('public.xp_award_ledger') IS NULL THEN
        RAISE EXCEPTION '044 check FAIL: public.xp_award_ledger missing';
    END IF;

    v_oid := to_regprocedure('public.award_xp_idempotent(text,text,integer)');
    IF v_oid IS NULL THEN
        RAISE EXCEPTION '044 check FAIL: public.award_xp_idempotent(text,text,integer) missing';
    END IF;

    -- ACL checks
    IF has_function_privilege('public', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '044 check FAIL: PUBLIC has EXECUTE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon')
       AND has_function_privilege('anon', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '044 check FAIL: anon has EXECUTE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated')
       AND has_function_privilege('authenticated', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '044 check FAIL: authenticated has EXECUTE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role')
       AND NOT has_function_privilege('service_role', v_oid, 'EXECUTE') THEN
        RAISE EXCEPTION '044 check FAIL: service_role missing EXECUTE';
    END IF;

    DELETE FROM public.users WHERE user_id IN (v_u1, v_u2);
    INSERT INTO public.users (user_id, email, xp) VALUES
        (v_u1, 'verify044_a@example.invalid', 0),
        (v_u2, 'verify044_b@example.invalid', 0);
    INSERT INTO public.profiles (user_id, xp) VALUES (v_u1, 0), (v_u2, 0);

    -- 1. First valid attempt awards XP once
    v_res1 := public.award_xp_idempotent('att_044_1', v_u1, 10);
    IF (v_res1->>'duplicate')::boolean IS NOT FALSE OR (v_res1->>'xp_gain')::int <> 10 OR (v_res1->>'user_xp')::int <> 10 THEN
        RAISE EXCEPTION '044 check FAIL: first attempt unexpected %', v_res1;
    END IF;

    -- 2. Identical retry returns original result without awarding again
    v_res2 := public.award_xp_idempotent('att_044_1', v_u1, 10);
    IF (v_res2->>'duplicate')::boolean IS NOT TRUE OR (v_res2->>'xp_gain')::int <> 0 OR (v_res2->>'xp_awarded')::int <> 10 THEN
        RAISE EXCEPTION '044 check FAIL: duplicate retry unexpected %', v_res2;
    END IF;
    SELECT xp INTO v_uxp FROM public.users WHERE user_id = v_u1;
    SELECT xp INTO v_pxp FROM public.profiles WHERE user_id = v_u1;
    IF v_uxp <> 10 OR v_pxp <> 10 THEN
        RAISE EXCEPTION '044 check FAIL: duplicate incremented XP (users=%, profiles=%)', v_uxp, v_pxp;
    END IF;

    -- 3. Same attempt_id with different amount rejected
    v_caught := false;
    BEGIN PERFORM public.award_xp_idempotent('att_044_1', v_u1, 2); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '044 check FAIL: different amount not rejected'; END IF;

    -- 4. Same attempt_id with different user rejected
    v_caught := false;
    BEGIN PERFORM public.award_xp_idempotent('att_044_1', v_u2, 10); EXCEPTION WHEN SQLSTATE '22023' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '044 check FAIL: different user not rejected'; END IF;

    -- 5. Old attempt (>90 days) replayed must still be blocked permanently
    IF to_regprocedure('public.purge_expired_xp_award_ledger(integer)') IS NOT NULL THEN
        RAISE EXCEPTION '044 check FAIL: purge_expired_xp_award_ledger must not exist';
    END IF;
    UPDATE public.xp_award_ledger
       SET created_at = now() - interval '120 days'
     WHERE attempt_id = 'att_044_1';
    v_res2 := public.award_xp_idempotent('att_044_1', v_u1, 10);
    IF (v_res2->>'duplicate')::boolean IS NOT TRUE OR (v_res2->>'xp_gain')::int <> 0 THEN
        RAISE EXCEPTION '044 check FAIL: 120-day-old replay was not blocked %', v_res2;
    END IF;
    SELECT xp INTO v_uxp FROM public.users WHERE user_id = v_u1;
    SELECT xp INTO v_pxp FROM public.profiles WHERE user_id = v_u1;
    IF v_uxp <> 10 OR v_pxp <> 10 THEN
        RAISE EXCEPTION '044 check FAIL: 120-day-old replay mutated XP (users=%, profiles=%)', v_uxp, v_pxp;
    END IF;

    -- 6. Different attempt_id awards independently
    v_res3 := public.award_xp_idempotent('att_044_2', v_u1, 2);
    IF (v_res3->>'duplicate')::boolean IS NOT FALSE OR (v_res3->>'user_xp')::int <> 12 THEN
        RAISE EXCEPTION '044 check FAIL: second distinct attempt unexpected %', v_res3;
    END IF;

    -- 7. Failure (missing user) rolls back ledger row too
    v_caught := false;
    BEGIN PERFORM public.award_xp_idempotent('att_044_missing', 'user_does_not_exist_044', 10); EXCEPTION WHEN SQLSTATE 'P0002' THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '044 check FAIL: missing user not rejected'; END IF;
    SELECT count(*) INTO v_cnt FROM public.xp_award_ledger WHERE attempt_id = 'att_044_missing';
    IF v_cnt <> 0 THEN
        RAISE EXCEPTION '044 check FAIL: failed attempt left ledger row';
    END IF;

    DELETE FROM public.users WHERE user_id IN (v_u1, v_u2);
    RAISE NOTICE 'Migration 044 functional & security verification PASSED';
END
$$;
