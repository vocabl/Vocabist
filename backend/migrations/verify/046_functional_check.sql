-- ============================================================
-- Functional & security verification for Migration 046. One transaction, ROLLED BACK at the end.
-- ============================================================
BEGIN;

DO $$
DECLARE
    v_caught boolean;
    v_m      jsonb;
    v_uid    text := 'user_verify046';
    t        text;
BEGIN
    FOREACH t IN ARRAY ARRAY['platform_flags', 'announcements', 'support_cases', 'support_case_notes'] LOOP
        IF to_regclass('public.' || t) IS NULL THEN RAISE EXCEPTION '046 check FAIL: % missing', t; END IF;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass) THEN
            RAISE EXCEPTION '046 check FAIL: RLS off on %', t; END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') AND has_table_privilege('anon', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION '046 check FAIL: anon can read %', t; END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') AND has_table_privilege('authenticated', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION '046 check FAIL: authenticated can read %', t; END IF;
    END LOOP;
    IF to_regprocedure('public.admin_metrics(date,date)') IS NULL THEN RAISE EXCEPTION '046 check FAIL: admin_metrics missing'; END IF;
    IF has_function_privilege('public', 'public.admin_metrics(date,date)', 'EXECUTE') THEN
        RAISE EXCEPTION '046 check FAIL: PUBLIC can run admin_metrics'; END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        IF NOT has_function_privilege('service_role', 'public.admin_metrics(date,date)', 'EXECUTE') THEN
            RAISE EXCEPTION '046 check FAIL: service_role cannot run admin_metrics'; END IF;
        IF has_table_privilege('service_role', 'public.support_case_notes', 'UPDATE')
           OR has_table_privilege('service_role', 'public.support_case_notes', 'DELETE') THEN
            RAISE EXCEPTION '046 check FAIL: service_role may change support notes'; END IF;
    END IF;

    -- protected areas can never become flags
    FOREACH t IN ARRAY ARRAY['xp_multiplier', 'fsrs_v7', 'content_audio_tts', 'disable_bolt', 'pro_tier_for_all', 'grant_role'] LOOP
        v_caught := false;
        BEGIN
            INSERT INTO public.platform_flags (key, updated_by) VALUES (t, 'verify');
        EXCEPTION WHEN check_violation THEN v_caught := true; END;
        IF NOT v_caught THEN RAISE EXCEPTION '046 check FAIL: protected flag % accepted', t; END IF;
    END LOOP;
    INSERT INTO public.platform_flags (key, updated_by) VALUES ('learner_announcements', 'verify');

    -- announcements: schedule and publish need their actor
    v_caught := false;
    BEGIN
        INSERT INTO public.announcements (id, title, body, status, created_by, updated_by)
            VALUES ('ann_' || repeat('0', 16), 'Title', 'Body text', 'PUBLISHED', 'verify', 'verify');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '046 check FAIL: publication without publisher accepted'; END IF;

    -- support notes are append-only; deleting the case (account deletion) still cascades
    INSERT INTO public.users (user_id, email) VALUES (v_uid, 'verify046@example.invalid');
    INSERT INTO public.support_cases (id, user_id, subject, category, opened_by)
        VALUES ('case_' || repeat('1', 16), v_uid, 'Cannot sign in', 'sign_in', 'verify');
    INSERT INTO public.support_case_notes (case_id, author, body) VALUES ('case_' || repeat('1', 16), 'verify', 'Checked.');
    v_caught := false;
    BEGIN
        UPDATE public.support_case_notes SET body = 'x' WHERE case_id = 'case_' || repeat('1', 16);
    EXCEPTION WHEN insufficient_privilege THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '046 check FAIL: note edited'; END IF;
    DELETE FROM public.users WHERE user_id = v_uid;
    IF EXISTS (SELECT 1 FROM public.support_case_notes WHERE case_id = 'case_' || repeat('1', 16)) THEN
        RAISE EXCEPTION '046 check FAIL: notes survived the account'; END IF;

    -- metrics: bounded range, aggregate shape
    v_m := public.admin_metrics(current_date - 6, current_date);
    IF jsonb_array_length(v_m->'daily') <> 7 OR NOT (v_m ? 'active_users') THEN
        RAISE EXCEPTION '046 check FAIL: metrics shape'; END IF;
    v_caught := false;
    BEGIN
        PERFORM public.admin_metrics(current_date - 400, current_date);
    EXCEPTION WHEN invalid_parameter_value THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '046 check FAIL: unbounded range accepted'; END IF;
END
$$;

SELECT 'M046_FUNCTIONAL_OK' AS result;
ROLLBACK;
