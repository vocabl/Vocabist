-- ============================================================
-- Functional & security verification for Migration 047. One transaction, ROLLED BACK at the end.
-- ============================================================
BEGIN;

DO $$
DECLARE
    v_caught boolean;
    v_uid    text := 'user_verify047';
    v_fp     text := repeat('a', 32);
    v_hash   text := 'eh1:' || repeat('b', 64);
    t        text;
BEGIN
    FOREACH t IN ARRAY ARRAY['admin_role_assignments', 'exam_review_decisions', 'exam_review_events'] LOOP
        IF to_regclass('public.' || t) IS NULL THEN RAISE EXCEPTION '047 check FAIL: % missing', t; END IF;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass) THEN
            RAISE EXCEPTION '047 check FAIL: RLS off on %', t; END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') AND has_table_privilege('anon', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION '047 check FAIL: anon can read %', t; END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') AND has_table_privilege('authenticated', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION '047 check FAIL: authenticated can read %', t; END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        IF has_table_privilege('service_role', 'public.exam_review_events', 'UPDATE')
           OR has_table_privilege('service_role', 'public.exam_review_events', 'DELETE') THEN
            RAISE EXCEPTION '047 check FAIL: service_role may change exam review events'; END IF;
        IF has_table_privilege('service_role', 'public.exam_review_decisions', 'DELETE') THEN
            RAISE EXCEPTION '047 check FAIL: service_role may delete exam review decisions'; END IF;
    END IF;

    INSERT INTO public.users (user_id, email) VALUES (v_uid, 'verify047@example.invalid');

    -- super_admin can never be assigned in the app; unknown roles and self-assignment are refused
    FOREACH t IN ARRAY ARRAY['super_admin', 'root', 'owner'] LOOP
        v_caught := false;
        BEGIN
            INSERT INTO public.admin_role_assignments (user_id, roles, assigned_by, reason)
                VALUES (v_uid, ARRAY[t], 'user_other', 'verification');
        EXCEPTION WHEN check_violation THEN v_caught := true; END;
        IF NOT v_caught THEN RAISE EXCEPTION '047 check FAIL: role % accepted', t; END IF;
    END LOOP;
    v_caught := false;
    BEGIN
        INSERT INTO public.admin_role_assignments (user_id, roles, assigned_by, reason)
            VALUES (v_uid, ARRAY['support'], v_uid, 'verification');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '047 check FAIL: self-assignment accepted'; END IF;
    INSERT INTO public.admin_role_assignments (user_id, roles, assigned_by, reason)
        VALUES (v_uid, ARRAY['support', 'analyst'], 'user_other', 'verification');

    -- approval is refused for AI/unverified sources and for licences that do not permit it
    v_caught := false;
    BEGIN
        INSERT INTO public.exam_review_decisions (fingerprint, dataset_id, content_hash, exam_slug, source_id, source_type,
                                                  license_status, review_status, reviewed_by, reason)
            VALUES (v_fp, 'verify', v_hash, 'ssc_cgl', 'src', 'ai_generated_practice', 'owned', 'approved', 'user_other', 'verification');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '047 check FAIL: AI practice approved'; END IF;
    v_caught := false;
    BEGIN
        INSERT INTO public.exam_review_decisions (fingerprint, dataset_id, content_hash, exam_slug, source_id, source_type,
                                                  license_status, review_status, reviewed_by, reason)
            VALUES (v_fp, 'verify', v_hash, 'ssc_cgl', 'src', 'editorial_practice', 'reference_only', 'approved', 'user_other', 'verification');
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '047 check FAIL: reference_only approved'; END IF;
    INSERT INTO public.exam_review_decisions (fingerprint, dataset_id, content_hash, exam_slug, source_id, source_type,
                                              license_status, review_status, reviewed_by, reason)
        VALUES (v_fp, 'verify', v_hash, 'ssc_cgl', 'src', 'editorial_practice', 'owned', 'approved', 'user_other', 'verification');

    -- events are append-only
    INSERT INTO public.exam_review_events (fingerprint, content_hash, from_status, to_status, reviewer_id, reason)
        VALUES (v_fp, v_hash, 'pending_review', 'approved', 'user_other', 'verification');
    v_caught := false;
    BEGIN
        UPDATE public.exam_review_events SET reason = 'changed' WHERE fingerprint = v_fp;
    EXCEPTION WHEN insufficient_privilege THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '047 check FAIL: review event edited'; END IF;
    v_caught := false;
    BEGIN
        DELETE FROM public.exam_review_events WHERE fingerprint = v_fp;
    EXCEPTION WHEN insufficient_privilege THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '047 check FAIL: review event deleted'; END IF;

    -- a deleted account keeps no role
    DELETE FROM public.users WHERE user_id = v_uid;
    IF EXISTS (SELECT 1 FROM public.admin_role_assignments WHERE user_id = v_uid) THEN
        RAISE EXCEPTION '047 check FAIL: role survived the account'; END IF;
END
$$;

SELECT 'M047_FUNCTIONAL_OK' AS result;
ROLLBACK;
