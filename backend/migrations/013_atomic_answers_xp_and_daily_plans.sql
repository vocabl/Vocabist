-- ============================================================
-- MIGRATION 013: Atomic answers + XP, attempt idempotency, one daily plan per day
-- Project  : Vocabist -> Supabase
-- Purpose  : Every scored answer (new or already started word) is recorded by
--            PostgreSQL in one transaction: progress row, answer event, XP. A
--            repeated attempt id is detected by the database on every API
--            instance. Daily plans are created once per student and learning day.
-- Safety   : Additive: two unique partial indexes and two functions. No data is
--            changed or deleted. If existing rows already break a new rule the
--            migration stops (RAISE) before creating anything; see the messages.
--            Safe to run more than once.
-- Depends  : 012 (first_learning_day, start_new_word)
-- Run via  : Supabase Dashboard -> SQL Editor, BEFORE deploying the API that calls
--            public.record_answer / public.get_or_create_daily_plan
--            (docs/DAILY_PLAN.md, "Deployment order").
-- ============================================================

-- ------------------------------------------------------------
-- 013-guard. Dependency guard: stop before changing anything when an earlier
--       migration is missing (function bodies are not checked at creation).
-- ------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'user_word_progress' AND column_name = 'first_learning_day') THEN
        RAISE EXCEPTION 'migration 013: run 012 first (user_word_progress.first_learning_day is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 013a. Pre-checks: never build a unique index over rows that violate it.
--   Answer events written by record_answer carry props.xp_gain (the XP ledger);
--   no earlier code wrote that key, so the attempt rule only covers new rows and
--   cannot conflict with history. Daily plans: one per (user, plan_date); if any
--   student already has two, stop and let an operator decide (nothing is merged).
-- ------------------------------------------------------------
DO $$
DECLARE
    v_dup_attempts INTEGER;
    v_dup_plans    INTEGER;
BEGIN
    SELECT count(*) INTO v_dup_attempts FROM (
        SELECT 1 FROM public.analytics_events
        WHERE event = 'answer_submitted' AND props ? 'xp_gain' AND props->>'attempt_id' IS NOT NULL
        GROUP BY user_id, props->>'attempt_id' HAVING count(*) > 1) d;
    IF v_dup_attempts > 0 THEN
        RAISE EXCEPTION 'migration 013: % duplicate ledger attempt ids exist; inspect them with: SELECT user_id, props->>''attempt_id'', count(*) FROM analytics_events WHERE event = ''answer_submitted'' AND props ? ''xp_gain'' GROUP BY 1, 2 HAVING count(*) > 1', v_dup_attempts;
    END IF;

    SELECT count(*) INTO v_dup_plans FROM (
        SELECT 1 FROM public.analytics_events
        WHERE event = 'daily_plan_created'
        GROUP BY user_id, props->>'plan_date' HAVING count(*) > 1) d;
    IF v_dup_plans > 0 THEN
        RAISE EXCEPTION 'migration 013: % (user, plan_date) pairs have more than one stored daily plan. The API uses the earliest one. Nothing was changed. Inspect with: SELECT user_id, props->>''plan_date'', count(*), min(created_at) FROM analytics_events WHERE event = ''daily_plan_created'' GROUP BY 1, 2 HAVING count(*) > 1; then decide which rows to keep before re-running.', v_dup_plans;
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 013b. Unique keys.
-- ------------------------------------------------------------
-- One recorded answer per (student, attempt id). NULL attempt ids (older apps) are
-- not covered: each such request is a separate answer.
CREATE UNIQUE INDEX IF NOT EXISTS analytics_answer_attempt_unique
    ON public.analytics_events (user_id, (props->>'attempt_id'))
    WHERE event = 'answer_submitted' AND props ? 'xp_gain' AND props->>'attempt_id' IS NOT NULL;

-- One daily plan per (student, learning day).
CREATE UNIQUE INDEX IF NOT EXISTS analytics_daily_plan_unique
    ON public.analytics_events (user_id, (props->>'plan_date'))
    WHERE event = 'daily_plan_created';

-- ------------------------------------------------------------
-- 013c. public.record_answer
--   One scored answer, in one transaction:
--     1. per-student advisory lock (the same key as start_new_word, so both
--        functions serialise during a rolling deploy; other students never wait)
--     2. attempt id already recorded           -> 'duplicate' (+ the recorded answer)
--     3. progress row present: it must still have p_expected_times_seen answers,
--        else -> 'stale' (another answer landed first; the API re-reads and
--        recomputes, so no update is lost). Then it is updated.
--        No row: p_expected_times_seen must be NULL (else 'stale'); the daily
--        new-word allowance applies exactly as in start_new_word ('limit'), and
--        the row is inserted with first_learning_day.
--     4. the answer_submitted event, with xp_gain (the XP ledger row)
--     5. users.xp and profiles.xp += p_xp_gain
--     6. word_mastered event when p_just_mastered
--   Any error rolls everything back. Lock waits are bounded by lock_timeout.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.record_answer(
    p_user_id              TEXT,
    p_word_id              TEXT,
    p_attempt_id           TEXT,
    p_learning_day         DATE,
    p_daily_limit          INTEGER,
    p_expected_times_seen  INTEGER,
    p_progress             JSONB,
    p_answer_props         JSONB,
    p_xp_gain              INTEGER,
    p_just_mastered        BOOLEAN DEFAULT FALSE
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_utc_today DATE := (now() AT TIME ZONE 'UTC')::date;
    v_seen      INTEGER;
    v_found     BOOLEAN;
    v_latest    DATE;
    v_day       DATE := p_learning_day;
    v_used      INTEGER;
    v_new       BOOLEAN := FALSE;
    v_prior     JSONB;
    v_event_id  BIGINT;
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' OR p_word_id IS NULL OR p_word_id = '' THEN
        RAISE EXCEPTION 'record_answer: user and word are required' USING ERRCODE = '22023';
    END IF;
    IF p_attempt_id IS NOT NULL AND p_attempt_id !~ '^[A-Za-z0-9:_.-]{6,120}$' THEN
        RAISE EXCEPTION 'record_answer: invalid attempt id' USING ERRCODE = '22023';
    END IF;
    IF p_learning_day IS NULL OR p_learning_day < v_utc_today - 1 OR p_learning_day > v_utc_today + 3 THEN
        RAISE EXCEPTION 'record_answer: learning day % is outside the allowed range', p_learning_day
            USING ERRCODE = '22023';
    END IF;
    IF p_daily_limit IS NOT NULL AND (p_daily_limit < 0 OR p_daily_limit > 10000) THEN
        RAISE EXCEPTION 'record_answer: invalid daily limit %', p_daily_limit USING ERRCODE = '22023';
    END IF;
    IF p_xp_gain IS NULL OR p_xp_gain < 0 OR p_xp_gain > 1000 THEN
        RAISE EXCEPTION 'record_answer: invalid xp %', p_xp_gain USING ERRCODE = '22023';
    END IF;
    IF p_progress IS NULL OR jsonb_typeof(p_progress) <> 'object'
       OR p_answer_props IS NULL OR jsonb_typeof(p_answer_props) <> 'object' THEN
        RAISE EXCEPTION 'record_answer: progress and answer must be JSON objects' USING ERRCODE = '22023';
    END IF;

    -- 1.
    PERFORM pg_advisory_xact_lock(hashtextextended('vocabist.new_words:' || p_user_id, 0));

    -- 2. Any earlier answer with this attempt id (including ones recorded before 013).
    IF p_attempt_id IS NOT NULL THEN
        SELECT e.props INTO v_prior
        FROM public.analytics_events e
        WHERE e.user_id = p_user_id AND e.event = 'answer_submitted'
          AND e.props->>'attempt_id' = p_attempt_id
        ORDER BY e.created_at, e.id
        LIMIT 1;
        IF v_prior IS NOT NULL THEN
            RETURN jsonb_build_object('status', 'duplicate', 'prior', v_prior);
        END IF;
    END IF;

    -- 3.
    SELECT times_seen, TRUE INTO v_seen, v_found
    FROM public.user_word_progress
    WHERE user_id = p_user_id AND word_id = p_word_id
    FOR UPDATE;

    IF v_found THEN
        IF p_expected_times_seen IS NULL OR v_seen <> p_expected_times_seen THEN
            RETURN jsonb_build_object('status', 'stale', 'times_seen', v_seen);
        END IF;
        UPDATE public.user_word_progress p SET
            status = COALESCE(r.status, p.status),
            mastery_score = COALESCE(r.mastery_score, p.mastery_score),
            confidence_score = COALESCE(r.confidence_score, p.confidence_score),
            difficulty = COALESCE(r.difficulty, p.difficulty),
            times_seen = COALESCE(r.times_seen, p.times_seen),
            times_correct = COALESCE(r.times_correct, p.times_correct),
            times_wrong = COALESCE(r.times_wrong, p.times_wrong),
            consecutive_correct = COALESCE(r.consecutive_correct, p.consecutive_correct),
            review_interval = COALESCE(r.review_interval, p.review_interval),
            last_reviewed_at = r.last_reviewed_at,
            next_review_at = r.next_review_at,
            average_response_time = COALESCE(r.average_response_time, p.average_response_time),
            recent_results = COALESCE(r.recent_results, p.recent_results),
            last_reason_codes = COALESCE(r.last_reason_codes, p.last_reason_codes),
            updated_at = now()
        FROM jsonb_populate_record(NULL::public.user_word_progress, p_progress) r
        WHERE p.user_id = p_user_id AND p.word_id = p_word_id;
    ELSE
        IF p_expected_times_seen IS NOT NULL THEN
            RETURN jsonb_build_object('status', 'stale', 'times_seen', NULL);
        END IF;
        SELECT max(first_learning_day) INTO v_latest
        FROM public.user_word_progress
        WHERE user_id = p_user_id AND first_learning_day IS NOT NULL
          AND first_learning_day <= p_learning_day + 2;
        v_day := GREATEST(p_learning_day, COALESCE(v_latest, p_learning_day));
        SELECT count(*) INTO v_used
        FROM public.user_word_progress
        WHERE user_id = p_user_id AND first_learning_day = v_day;
        IF p_daily_limit IS NOT NULL AND v_used >= p_daily_limit THEN
            RETURN jsonb_build_object('status', 'limit', 'learning_day', v_day, 'used', v_used);
        END IF;
        INSERT INTO public.user_word_progress (
            user_id, word_id, status, mastery_score, confidence_score, difficulty,
            times_seen, times_correct, times_wrong, consecutive_correct, review_interval,
            last_reviewed_at, next_review_at, average_response_time, recent_results,
            last_reason_codes, created_at, updated_at, first_learning_day)
        SELECT p_user_id, p_word_id,
               COALESCE(r.status, 'NEW'), COALESCE(r.mastery_score, 0), COALESCE(r.confidence_score, 0),
               COALESCE(r.difficulty, 0), COALESCE(r.times_seen, 0), COALESCE(r.times_correct, 0),
               COALESCE(r.times_wrong, 0), COALESCE(r.consecutive_correct, 0), COALESCE(r.review_interval, 0),
               r.last_reviewed_at, r.next_review_at, COALESCE(r.average_response_time, 0),
               COALESCE(r.recent_results, '{}'), COALESCE(r.last_reason_codes, '{}'),
               COALESCE(r.created_at, now()), r.updated_at, v_day
        FROM jsonb_populate_record(NULL::public.user_word_progress, p_progress) r;
        v_new := TRUE;
    END IF;

    -- 4. The answer and its XP (ledger row). The unique index backs up step 2.
    BEGIN
        INSERT INTO public.analytics_events (user_id, event, props, created_at)
        VALUES (p_user_id, 'answer_submitted',
                p_answer_props || jsonb_build_object(
                    'word_id', p_word_id, 'attempt_id', p_attempt_id, 'new_word', v_new,
                    'local_date', to_char(v_day, 'YYYY-MM-DD'), 'xp_gain', p_xp_gain),
                now())
        RETURNING id INTO v_event_id;
    EXCEPTION WHEN unique_violation THEN
        -- Only reachable if the lock were bypassed: undo this call's writes.
        RAISE EXCEPTION 'record_answer: attempt % was recorded concurrently', p_attempt_id
            USING ERRCODE = '40001';
    END;

    -- 5. XP balance, in the same transaction as its ledger row.
    IF p_xp_gain <> 0 THEN
        UPDATE public.users    SET xp = xp + p_xp_gain WHERE user_id = p_user_id;
        UPDATE public.profiles SET xp = xp + p_xp_gain WHERE user_id = p_user_id;
    END IF;

    -- 6.
    IF p_just_mastered THEN
        INSERT INTO public.analytics_events (user_id, event, props, created_at)
        VALUES (p_user_id, 'word_mastered', jsonb_build_object('word_id', p_word_id), now());
    END IF;

    RETURN jsonb_build_object('status', 'recorded', 'answer_id', v_event_id, 'new_word', v_new,
                              'learning_day', to_char(v_day, 'YYYY-MM-DD'), 'xp_gain', p_xp_gain);
END;
$$;

COMMENT ON FUNCTION public.record_answer(TEXT, TEXT, TEXT, DATE, INTEGER, INTEGER, JSONB, JSONB, INTEGER, BOOLEAN) IS
    'One scored answer in one transaction: progress, answer event (XP ledger row, unique per attempt id), XP balance, daily new-word allowance. Returns {status: recorded|duplicate|stale|limit}. See migration 013.';

-- ------------------------------------------------------------
-- 013d. public.get_or_create_daily_plan
--   Store p_plan as the plan for (student, p_plan_date) unless one exists, and
--   return the stored plan either way. Concurrent callers wait for the first insert
--   (unique index) and all receive the same row. The stored plan is never changed.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.get_or_create_daily_plan(
    p_user_id   TEXT,
    p_plan_date DATE,
    p_plan      JSONB
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_utc_today DATE := (now() AT TIME ZONE 'UTC')::date;
    v_id        BIGINT;
    v_row       RECORD;
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' THEN
        RAISE EXCEPTION 'get_or_create_daily_plan: user is required' USING ERRCODE = '22023';
    END IF;
    IF p_plan_date IS NULL OR p_plan_date < v_utc_today - 1 OR p_plan_date > v_utc_today + 3 THEN
        RAISE EXCEPTION 'get_or_create_daily_plan: plan date % is outside the allowed range', p_plan_date
            USING ERRCODE = '22023';
    END IF;
    IF p_plan IS NULL OR jsonb_typeof(p_plan) <> 'object' THEN
        RAISE EXCEPTION 'get_or_create_daily_plan: plan must be a JSON object' USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.analytics_events (user_id, event, props, created_at)
    VALUES (p_user_id, 'daily_plan_created',
            jsonb_build_object('plan_date', to_char(p_plan_date, 'YYYY-MM-DD'), 'plan', p_plan), now())
    ON CONFLICT (user_id, (props->>'plan_date')) WHERE event = 'daily_plan_created' DO NOTHING
    RETURNING id INTO v_id;

    SELECT e.id, e.props->'plan' AS plan, e.created_at INTO v_row
    FROM public.analytics_events e
    WHERE e.user_id = p_user_id AND e.event = 'daily_plan_created'
      AND e.props->>'plan_date' = to_char(p_plan_date, 'YYYY-MM-DD')
    ORDER BY e.created_at, e.id
    LIMIT 1;
    IF v_row.id IS NULL THEN
        RAISE EXCEPTION 'get_or_create_daily_plan: plan not found after insert' USING ERRCODE = '40001';
    END IF;

    RETURN jsonb_build_object('status', CASE WHEN v_id IS NOT NULL THEN 'created' ELSE 'existing' END,
                              'plan_id', v_row.id, 'plan', v_row.plan, 'created_at', v_row.created_at,
                              'plan_date', to_char(p_plan_date, 'YYYY-MM-DD'));
END;
$$;

COMMENT ON FUNCTION public.get_or_create_daily_plan(TEXT, DATE, JSONB) IS
    'Create-or-get the one daily plan for (user, learning day); unique index analytics_daily_plan_unique. See migration 013.';

-- ------------------------------------------------------------
-- 013e. Only the API (service_role) may call them.
-- ------------------------------------------------------------
REVOKE EXECUTE ON FUNCTION public.record_answer(TEXT, TEXT, TEXT, DATE, INTEGER, INTEGER, JSONB, JSONB, INTEGER, BOOLEAN) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.get_or_create_daily_plan(TEXT, DATE, JSONB) FROM PUBLIC;
DO $$
DECLARE
    f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'public.record_answer(TEXT, TEXT, TEXT, DATE, INTEGER, INTEGER, JSONB, JSONB, INTEGER, BOOLEAN)',
        'public.get_or_create_daily_plan(TEXT, DATE, JSONB)']
    LOOP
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
