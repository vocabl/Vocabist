-- ============================================================
-- MIGRATION 014: Atomic, idempotent session completion
-- Project  : Vocabist -> Supabase
-- Purpose  : Finishing a practice session (streak, study_sessions row, completion
--            event) happens once per (student, session id), in one transaction, on
--            every API instance. Retries return the stored result.
-- Safety   : Additive: two partial indexes and one function. No data is changed or
--            deleted. Historical duplicate completion events (from before this
--            migration) are reported with a NOTICE and left as they are; they do
--            not block the migration. Safe to run more than once.
-- Depends  : 003 (users, profiles), 004 (study_sessions), 006 (analytics_events).
--            Deploy after 010-013 (the API release that calls this needs all of them).
-- Run via  : Supabase Dashboard -> SQL Editor, BEFORE deploying the API that calls
--            public.complete_session (docs/DAILY_PLAN.md, "Deployment order").
-- ============================================================

-- ------------------------------------------------------------
-- 014a. Report historical duplicates (nothing is merged or deleted).
--   Completion events written by complete_session carry props.result (the stored
--   response); no earlier code wrote that key, so the unique rule below only covers
--   new rows and existing history cannot violate it.
-- ------------------------------------------------------------
DO $$
DECLARE
    v_legacy_dups INTEGER;
    v_new_dups    INTEGER;
BEGIN
    SELECT count(*) INTO v_new_dups FROM (
        SELECT 1 FROM public.analytics_events
        WHERE event = 'learning_session_completed' AND props ? 'result' AND props->>'session_id' IS NOT NULL
        GROUP BY user_id, props->>'session_id' HAVING count(*) > 1) d;
    IF v_new_dups > 0 THEN
        RAISE EXCEPTION 'migration 014: % sessions already have more than one stored completion result; nothing was changed. Inspect with: SELECT user_id, props->>''session_id'', count(*) FROM analytics_events WHERE event = ''learning_session_completed'' AND props ? ''result'' GROUP BY 1, 2 HAVING count(*) > 1', v_new_dups;
    END IF;
    SELECT count(*) INTO v_legacy_dups FROM (
        SELECT 1 FROM public.analytics_events
        WHERE event = 'learning_session_completed' AND props->>'session_id' IS NOT NULL
        GROUP BY user_id, props->>'session_id' HAVING count(*) > 1) d;
    IF v_legacy_dups > 0 THEN
        RAISE NOTICE 'migration 014: % sessions have duplicate completion events from before this migration; they are kept unchanged (the earliest is treated as the completion).', v_legacy_dups;
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 014b. Indexes.
-- ------------------------------------------------------------
-- One stored completion per (student, session id).
CREATE UNIQUE INDEX IF NOT EXISTS analytics_session_completed_unique
    ON public.analytics_events (user_id, (props->>'session_id'))
    WHERE event = 'learning_session_completed' AND props ? 'result' AND props->>'session_id' IS NOT NULL;

-- Lookup of any completion for a session, including ones recorded before 014.
CREATE INDEX IF NOT EXISTS analytics_session_completed_lookup
    ON public.analytics_events (user_id, (props->>'session_id'))
    WHERE event = 'learning_session_completed';

-- ------------------------------------------------------------
-- 014c. public.complete_session
--   One call = one transaction:
--     1. lock the student's users row, then profiles row (FOR UPDATE; the same order
--        as record_answer, so the two cannot deadlock). This serialises one
--        student's completions (the streak is per student); other students never wait.
--     2. a completion for (student, session) already exists -> 'duplicate' with the
--        stored props (incl. the original result and completed_at); nothing written
--     3. streak: the rule of daily_plan.next_streak, applied to the locked row:
--        unchanged unless p_counted and the day is later than last_active_date;
--        then +1 after yesterday, else 1. longest = max(longest, streak)
--     4. update profiles (streak, longest_streak, last_active_date) and users.streak
--     5. insert the study_sessions row and the completion event with the result
--   Any error rolls everything back. Lock waits are bounded by lock_timeout.
--   The API decides eligibility (answers recorded for this session by this student)
--   and passes the learning day it computed; this function invents no other rule.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.complete_session(
    p_user_id      TEXT,
    p_session_id   TEXT,
    p_learning_day DATE,
    p_counted      BOOLEAN,
    p_answered     INTEGER,
    p_correct      INTEGER,
    p_duration_ms  INTEGER,
    p_source       TEXT,
    p_result       JSONB
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_utc_today DATE := (now() AT TIME ZONE 'UTC')::date;
    v_user      TEXT;
    v_streak    INTEGER;
    v_longest   INTEGER;
    v_last      DATE;
    v_prior     JSONB;
    v_result    JSONB;
    v_now       TIMESTAMPTZ := now();
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' THEN
        RAISE EXCEPTION 'complete_session: user is required' USING ERRCODE = '22023';
    END IF;
    IF p_session_id IS NULL OR p_session_id !~ '^s[0-9]{13}_[0-9a-f]{8}$' THEN
        RAISE EXCEPTION 'complete_session: invalid session id' USING ERRCODE = '22023';
    END IF;
    IF p_learning_day IS NULL OR p_learning_day < v_utc_today - 1 OR p_learning_day > v_utc_today + 3 THEN
        RAISE EXCEPTION 'complete_session: learning day % is outside the allowed range', p_learning_day
            USING ERRCODE = '22023';
    END IF;
    IF p_answered IS NULL OR p_answered < 1 OR p_answered > 10000
       OR p_correct IS NULL OR p_correct < 0 OR p_correct > p_answered THEN
        RAISE EXCEPTION 'complete_session: invalid answer counts' USING ERRCODE = '22023';
    END IF;
    IF p_duration_ms IS NULL OR p_duration_ms < 0 OR p_source IS NULL OR length(p_source) > 40 THEN
        RAISE EXCEPTION 'complete_session: invalid duration or source' USING ERRCODE = '22023';
    END IF;
    IF p_result IS NULL OR jsonb_typeof(p_result) <> 'object' THEN
        RAISE EXCEPTION 'complete_session: result must be a JSON object' USING ERRCODE = '22023';
    END IF;

    -- 1.
    SELECT user_id INTO v_user FROM public.users WHERE user_id = p_user_id FOR UPDATE;
    IF v_user IS NULL THEN
        RAISE EXCEPTION 'complete_session: unknown user' USING ERRCODE = '22023';
    END IF;
    SELECT streak, longest_streak, last_active_date INTO v_streak, v_longest, v_last
    FROM public.profiles WHERE user_id = p_user_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'complete_session: profile missing' USING ERRCODE = '22023';
    END IF;

    -- 2.
    SELECT e.props INTO v_prior
    FROM public.analytics_events e
    WHERE e.user_id = p_user_id AND e.event = 'learning_session_completed'
      AND e.props->>'session_id' = p_session_id
    ORDER BY e.created_at, e.id
    LIMIT 1;
    IF v_prior IS NOT NULL THEN
        RETURN jsonb_build_object('status', 'duplicate', 'prior', v_prior);
    END IF;

    -- 3.
    v_streak := COALESCE(v_streak, 0);
    v_longest := COALESCE(v_longest, 0);
    IF p_counted AND (v_last IS NULL OR v_last < p_learning_day) THEN
        v_streak := CASE WHEN v_last = p_learning_day - 1 THEN v_streak + 1 ELSE 1 END;
        v_last := p_learning_day;
    END IF;
    v_longest := GREATEST(v_longest, v_streak);

    -- 4.
    UPDATE public.profiles
    SET streak = v_streak, longest_streak = v_longest, last_active_date = v_last
    WHERE user_id = p_user_id;
    UPDATE public.users SET streak = v_streak WHERE user_id = p_user_id;

    -- 5.
    v_result := p_result || jsonb_build_object(
        'streak', v_streak, 'longest_streak', v_longest,
        'last_active_date', to_char(v_last, 'YYYY-MM-DD'),
        'learning_day', to_char(p_learning_day, 'YYYY-MM-DD'),
        'completed_at', to_char(v_now AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
    INSERT INTO public.study_sessions (user_id, answered, correct, duration_ms, source, created_at)
    VALUES (p_user_id, p_answered, p_correct, p_duration_ms, p_source, v_now);
    INSERT INTO public.analytics_events (user_id, event, props, created_at)
    VALUES (p_user_id, 'learning_session_completed',
            jsonb_build_object('answered', p_answered, 'correct', p_correct, 'source', p_source,
                               'session_id', p_session_id, 'result', v_result),
            v_now);

    RETURN jsonb_build_object('status', 'completed', 'result', v_result);
END;
$$;

COMMENT ON FUNCTION public.complete_session(TEXT, TEXT, DATE, BOOLEAN, INTEGER, INTEGER, INTEGER, TEXT, JSONB) IS
    'Finish a practice session once per (user, session id): streak, study_sessions row and completion event in one transaction; retries return the stored result. See migration 014.';

-- ------------------------------------------------------------
-- 014d. Only the API (service_role) may call it.
-- ------------------------------------------------------------
REVOKE EXECUTE ON FUNCTION public.complete_session(TEXT, TEXT, DATE, BOOLEAN, INTEGER, INTEGER, INTEGER, TEXT, JSONB) FROM PUBLIC;
DO $$
DECLARE
    f TEXT := 'public.complete_session(TEXT, TEXT, DATE, BOOLEAN, INTEGER, INTEGER, INTEGER, TEXT, JSONB)';
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT EXECUTE ON FUNCTION ' || f || ' TO service_role';
    END IF;
END
$$;
