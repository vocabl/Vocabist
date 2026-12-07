-- ============================================================
-- MIGRATION 019: Row-level security baseline for every application table
-- Project  : Vocabist -> Supabase
-- Purpose  : Until now RLS on the tables of 001-008 (users, user_sessions, profiles,
--            progress, analytics, ...) was enabled only by the Python script
--            migrations/enable_rls.py, not by any SQL migration. A database built
--            from the SQL files alone therefore exposed those tables, including
--            session tokens, to Supabase's anon and authenticated API roles.
--            This migration makes the protection part of the SQL sequence:
--              * RLS enabled on every Vocabist table (no policies: only the API,
--                which uses service_role and bypasses RLS, can read or write);
--              * table, sequence and function privileges of anon / authenticated
--                revoked (Supabase grants them by default on new objects);
--              * service_role keeps full access.
-- Safety   : No data is read or changed. The API is unaffected (service_role). Any
--            client that used the anon or authenticated key directly against these
--            tables would stop working; the Vocabist app never does (it calls the API).
--            Tables that do not exist are skipped. Safe to run more than once.
-- Depends  : 001-018 (skips missing tables, so it can also run earlier)
-- Run via  : Supabase Dashboard -> SQL Editor (any time; no API release needed).
-- Rollback : ALTER TABLE ... DISABLE ROW LEVEL SECURITY per table (not advised).
-- ============================================================

DO $$
DECLARE
    t TEXT;
    roles TEXT[] := ARRAY[]::TEXT[];
    r TEXT;
BEGIN
    FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            roles := roles || r;
        END IF;
    END LOOP;

    FOREACH t IN ARRAY ARRAY[
        -- 001 reference data
        'topics', 'exams', 'articles',
        -- 002 words
        'words',
        -- 003 accounts (user_sessions holds bearer tokens)
        'users', 'user_sessions', 'profiles', 'subscriptions',
        -- 004 progress
        'user_word_progress', 'saved_words', 'study_sessions',
        -- 005 AI and audio caches
        'ai_coach_content', 'ai_coach_usage', 'tts_cache',
        -- 006 analytics (answers, XP ledger, plans)
        'analytics_events',
        -- 009 semantic search
        'word_embeddings', 'embedding_jobs',
        -- 010, 015, 016, 018
        'password_reset_tokens', 'learning_sessions',
        'entitlement_grants', 'billing_events', 'entitlement_audit_log',
        'content_audit_log']
    LOOP
        IF to_regclass('public.' || t) IS NULL THEN
            CONTINUE;
        END IF;
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        FOREACH r IN ARRAY roles LOOP
            EXECUTE format('REVOKE ALL ON public.%I FROM %I', t, r);
        END LOOP;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE format('GRANT ALL ON public.%I TO service_role', t);
        END IF;
    END LOOP;

    -- Sequences behind BIGSERIAL ids
    FOREACH r IN ARRAY roles LOOP
        EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', r);
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO service_role';
    END IF;

    -- Fixed search_path for the two helpers created without one (007, 015), like
    -- every other function in public.
    IF to_regprocedure('public.set_updated_at()') IS NOT NULL THEN
        EXECUTE 'ALTER FUNCTION public.set_updated_at() SET search_path = public, pg_temp';
    END IF;
    IF to_regprocedure('public.learning_session_state(public.learning_sessions)') IS NOT NULL THEN
        EXECUTE 'ALTER FUNCTION public.learning_session_state(public.learning_sessions) SET search_path = public, pg_temp';
        EXECUTE 'REVOKE EXECUTE ON FUNCTION public.learning_session_state(public.learning_sessions) FROM PUBLIC';
        FOREACH r IN ARRAY roles LOOP
            EXECUTE format('REVOKE EXECUTE ON FUNCTION public.learning_session_state(public.learning_sessions) FROM %I', r);
        END LOOP;
    END IF;

    -- Trigger helper of 007 (the other functions revoke their own grants)
    IF to_regprocedure('public.set_updated_at()') IS NOT NULL THEN
        EXECUTE 'REVOKE EXECUTE ON FUNCTION public.set_updated_at() FROM PUBLIC';
        FOREACH r IN ARRAY roles LOOP
            EXECUTE format('REVOKE EXECUTE ON FUNCTION public.set_updated_at() FROM %I', r);
        END LOOP;
    END IF;
END
$$;
