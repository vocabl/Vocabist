-- ============================================================
-- Functional & security verification for Migration 045.
-- Runs in one transaction that is ROLLED BACK: the test rows it writes never persist
-- (admin_action_log is append-only, so nothing could remove them afterwards).
-- ============================================================
BEGIN;

DO $$
DECLARE
    v_caught boolean;
    v_uid    text := 'user_verify045';
    v_tok    text := 'h1:verify045';
    v_hash   text := 'ah1:' || repeat('a', 64);
    v_n      integer;
BEGIN
    IF to_regclass('public.admin_action_log') IS NULL THEN RAISE EXCEPTION '045 check FAIL: admin_action_log missing'; END IF;
    IF to_regclass('public.admin_step_up_grants') IS NULL THEN RAISE EXCEPTION '045 check FAIL: admin_step_up_grants missing'; END IF;
    IF to_regclass('public.admin_audit_unified') IS NULL THEN RAISE EXCEPTION '045 check FAIL: admin_audit_unified missing'; END IF;

    -- RLS and privileges
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.admin_action_log'::regclass) THEN
        RAISE EXCEPTION '045 check FAIL: RLS off on admin_action_log'; END IF;
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.admin_step_up_grants'::regclass) THEN
        RAISE EXCEPTION '045 check FAIL: RLS off on admin_step_up_grants'; END IF;
    IF EXISTS (SELECT 1 FROM pg_policies WHERE tablename IN ('admin_action_log', 'admin_step_up_grants')) THEN
        RAISE EXCEPTION '045 check FAIL: client policies exist'; END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') AND (
           has_table_privilege('anon', 'public.admin_action_log', 'SELECT')
        OR has_table_privilege('anon', 'public.admin_step_up_grants', 'SELECT')
        OR has_table_privilege('anon', 'public.admin_audit_unified', 'SELECT')) THEN
        RAISE EXCEPTION '045 check FAIL: anon can read admin tables'; END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') AND (
           has_table_privilege('authenticated', 'public.admin_action_log', 'INSERT')
        OR has_table_privilege('authenticated', 'public.admin_step_up_grants', 'SELECT')) THEN
        RAISE EXCEPTION '045 check FAIL: authenticated can use admin tables'; END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        IF NOT has_table_privilege('service_role', 'public.admin_action_log', 'INSERT')
           OR NOT has_table_privilege('service_role', 'public.admin_action_log', 'SELECT') THEN
            RAISE EXCEPTION '045 check FAIL: service_role cannot append/read the log'; END IF;
        IF has_table_privilege('service_role', 'public.admin_action_log', 'UPDATE')
           OR has_table_privilege('service_role', 'public.admin_action_log', 'DELETE')
           OR has_table_privilege('service_role', 'public.admin_action_log', 'TRUNCATE') THEN
            RAISE EXCEPTION '045 check FAIL: service_role may change the log'; END IF;
    END IF;

    -- append-only, even for the owner
    INSERT INTO public.admin_action_log (actor_user_id, action, subject_type, result, source, content_hash)
        VALUES ('verify', 'verify.check', 'none', 'succeeded', 'system', v_hash);
    v_caught := false;
    BEGIN
        UPDATE public.admin_action_log SET reason = 'x' WHERE actor_user_id = 'verify';
    EXCEPTION WHEN insufficient_privilege THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '045 check FAIL: UPDATE allowed'; END IF;
    v_caught := false;
    BEGIN
        DELETE FROM public.admin_action_log WHERE actor_user_id = 'verify';
    EXCEPTION WHEN insufficient_privilege THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '045 check FAIL: DELETE allowed'; END IF;
    v_caught := false;
    BEGIN
        INSERT INTO public.admin_action_log (actor_user_id, action, subject_type, result, source, content_hash)
            VALUES ('verify', 'DROP TABLE', 'none', 'succeeded', 'system', v_hash);
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '045 check FAIL: invalid action accepted'; END IF;

    -- step-up grants cascade with their session and are bounded to 10 minutes
    INSERT INTO public.users (user_id, email) VALUES (v_uid, 'verify045@example.invalid');
    INSERT INTO public.user_sessions (session_token, user_id, expires_at) VALUES (v_tok, v_uid, now() + interval '1 day');
    INSERT INTO public.admin_step_up_grants (session_token, user_id, method, role_map_version, granted_at, expires_at)
        VALUES (v_tok, v_uid, 'password', 'rm1:verify', now(), now() + interval '10 minutes');
    v_caught := false;
    BEGIN
        UPDATE public.admin_step_up_grants SET expires_at = granted_at + interval '2 hours' WHERE session_token = v_tok;
    EXCEPTION WHEN check_violation THEN v_caught := true; END;
    IF NOT v_caught THEN RAISE EXCEPTION '045 check FAIL: grant longer than 10 minutes accepted'; END IF;
    UPDATE public.user_sessions SET session_token = v_tok || 'x' WHERE session_token = v_tok;
    SELECT count(*) INTO v_n FROM public.admin_step_up_grants WHERE session_token = v_tok || 'x';
    IF v_n <> 1 THEN RAISE EXCEPTION '045 check FAIL: token upgrade did not follow'; END IF;
    DELETE FROM public.user_sessions WHERE user_id = v_uid;
    SELECT count(*) INTO v_n FROM public.admin_step_up_grants WHERE user_id = v_uid;
    IF v_n <> 0 THEN RAISE EXCEPTION '045 check FAIL: grant survived its session'; END IF;

    -- the unified view includes the new log
    SELECT count(*) INTO v_n FROM public.admin_audit_unified WHERE source = 'admin' AND actor = 'verify';
    IF v_n <> 1 THEN RAISE EXCEPTION '045 check FAIL: unified view misses admin rows'; END IF;
END
$$;

SELECT 'M045_FUNCTIONAL_OK' AS result;
ROLLBACK;
