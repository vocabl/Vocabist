-- ============================================================
-- MIGRATION 012: Atomic daily new-word allowance
-- Project  : Vocabist -> Supabase
-- Purpose  : PostgreSQL decides whether a first answer may start a new word, so
--            the daily allowance holds across several API instances and
--            concurrent requests (the in-process lock only covered one process).
-- Safety   : Additive. One nullable column, two indexes, one function, and a
--            backfill of the new column only (rows where it is still NULL).
--            No existing value is changed or deleted. Safe to run more than once.
-- Depends  : 004 (user_word_progress), 006 (analytics_events), 011 (profiles.preferences)
-- Run via  : Supabase Dashboard -> SQL Editor, BEFORE deploying the API that calls
--            public.start_new_word (see docs/DAILY_PLAN.md, "Deployment order").
-- ============================================================

-- ------------------------------------------------------------
-- 012a. The learning day on which a word was started.
--   Set once, by public.start_new_word, when the first scored answer creates the
--   progress row. It is never updated afterwards (travel cannot move it).
--   NULL = legacy row, see the backfill below.
-- ------------------------------------------------------------
ALTER TABLE public.user_word_progress
    ADD COLUMN IF NOT EXISTS first_learning_day DATE;

COMMENT ON COLUMN public.user_word_progress.first_learning_day IS
    'Learning day (the student''s local day under the travel policy) of the first scored answer; counts toward that day''s new-word allowance. Written once by public.start_new_word.';

-- Count / latest-day lookups for one user (allowance check, never-earlier rule).
CREATE INDEX IF NOT EXISTS uwp_user_first_day_idx
    ON public.user_word_progress (user_id, first_learning_day)
    WHERE first_learning_day IS NOT NULL;

-- Retried answers: find an attempt id already recorded for this user.
CREATE INDEX IF NOT EXISTS analytics_answer_attempt_idx
    ON public.analytics_events (user_id, (props->>'attempt_id'))
    WHERE event = 'answer_submitted';

-- ------------------------------------------------------------
-- 012b. Backfill legacy rows (first_learning_day IS NULL).
--   1. The local_date stamped on the word's first answer (new_word = true), if any.
--   2. Otherwise the row's created_at in the student's stored IANA zone
--      (profiles.preferences->>'timezone', validated against pg_timezone_names),
--      or UTC when no valid zone is stored.
--   Only NULL values are written, so re-running changes nothing.
-- ------------------------------------------------------------
WITH stamped AS (
    SELECT DISTINCT ON (e.user_id, e.props->>'word_id')
           e.user_id, e.props->>'word_id' AS word_id, (e.props->>'local_date')::date AS day
    FROM public.analytics_events e
    WHERE e.event = 'answer_submitted'
      AND (e.props->>'new_word') = 'true'
      AND (e.props->>'local_date') ~ '^\d{4}-\d{2}-\d{2}$'
    ORDER BY e.user_id, e.props->>'word_id', e.created_at
)
UPDATE public.user_word_progress p
SET first_learning_day = s.day
FROM stamped s
WHERE p.first_learning_day IS NULL
  AND p.user_id = s.user_id AND p.word_id = s.word_id;

WITH valid_zones AS (
    SELECT name FROM pg_timezone_names
), zones AS (
    SELECT pr.user_id, pr.preferences->>'timezone' AS zone
    FROM public.profiles pr
    WHERE pr.preferences->>'timezone' IN (SELECT name FROM valid_zones)
)
UPDATE public.user_word_progress p
SET first_learning_day = (p.created_at AT TIME ZONE
        COALESCE((SELECT z.zone FROM zones z WHERE z.user_id = p.user_id), 'UTC'))::date
WHERE p.first_learning_day IS NULL;

-- ------------------------------------------------------------
-- 012c. public.start_new_word
--   Called by the API (supabase-py RPC) for the first scored answer on a word the
--   student has no progress row for. One call = one transaction:
--
--     1. lock this student's allowance (transaction-scoped advisory lock; other
--        students are not blocked)
--     2. same attempt already recorded            -> 'duplicate' (nothing written)
--     3. progress row already exists               -> 'exists'    (nothing written;
--        the API records it as an ordinary answer)
--     4. learning day = later of p_learning_day and the latest first_learning_day
--        already used (within two days): learning days never move backwards
--     5. new words already started that day >= p_daily_limit -> 'limit' (nothing written)
--     6. insert the progress row (first_learning_day = that day) and the
--        answer_submitted event (local_date = that day, new_word = true) -> 'started'
--
--   Any error rolls back both inserts. p_daily_limit NULL = unlimited (Pro).
--   p_learning_day is the API's learning day (daily_plan.effective_learning_day);
--   it must be within [UTC today - 1, UTC today + 3] (real zones span UTC-12..+14,
--   plus the two-day travel bound), so a stale or forged day is refused.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.start_new_word(
    p_user_id       TEXT,
    p_word_id       TEXT,
    p_learning_day  DATE,
    p_daily_limit   INTEGER,
    p_progress      JSONB,
    p_answer_props  JSONB,
    p_attempt_id    TEXT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_utc_today DATE := (now() AT TIME ZONE 'UTC')::date;
    v_latest    DATE;
    v_day       DATE;
    v_used      INTEGER;
    v_inserted  INTEGER;
    v_prior     JSONB;
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' OR p_word_id IS NULL OR p_word_id = '' THEN
        RAISE EXCEPTION 'start_new_word: user and word are required' USING ERRCODE = '22023';
    END IF;
    IF p_learning_day IS NULL OR p_learning_day < v_utc_today - 1 OR p_learning_day > v_utc_today + 3 THEN
        RAISE EXCEPTION 'start_new_word: learning day % is outside the allowed range', p_learning_day
            USING ERRCODE = '22023';
    END IF;
    IF p_daily_limit IS NOT NULL AND (p_daily_limit < 0 OR p_daily_limit > 10000) THEN
        RAISE EXCEPTION 'start_new_word: invalid daily limit %', p_daily_limit USING ERRCODE = '22023';
    END IF;
    IF p_progress IS NULL OR jsonb_typeof(p_progress) <> 'object'
       OR p_answer_props IS NULL OR jsonb_typeof(p_answer_props) <> 'object' THEN
        RAISE EXCEPTION 'start_new_word: progress and answer must be JSON objects' USING ERRCODE = '22023';
    END IF;

    -- 1. One decision at a time per student, across every API instance.
    PERFORM pg_advisory_xact_lock(hashtextextended('vocabist.new_words:' || p_user_id, 0));

    -- 2. Retried attempt (same attempt id): report the recorded answer.
    IF p_attempt_id IS NOT NULL AND p_attempt_id <> '' THEN
        SELECT e.props INTO v_prior
        FROM public.analytics_events e
        WHERE e.user_id = p_user_id AND e.event = 'answer_submitted'
          AND e.props->>'attempt_id' = p_attempt_id
        ORDER BY e.created_at
        LIMIT 1;
        IF v_prior IS NOT NULL THEN
            RETURN jsonb_build_object('status', 'duplicate', 'prior', v_prior);
        END IF;
    END IF;

    -- 3. Not a new word any more.
    IF EXISTS (SELECT 1 FROM public.user_word_progress
               WHERE user_id = p_user_id AND word_id = p_word_id) THEN
        RETURN jsonb_build_object('status', 'exists');
    END IF;

    -- 4. Learning days never move backwards (same rule as effective_learning_day).
    SELECT max(first_learning_day) INTO v_latest
    FROM public.user_word_progress
    WHERE user_id = p_user_id
      AND first_learning_day IS NOT NULL
      AND first_learning_day <= p_learning_day + 2;
    v_day := GREATEST(p_learning_day, COALESCE(v_latest, p_learning_day));

    -- 5. Allowance.
    SELECT count(*) INTO v_used
    FROM public.user_word_progress
    WHERE user_id = p_user_id AND first_learning_day = v_day;
    IF p_daily_limit IS NOT NULL AND v_used >= p_daily_limit THEN
        RETURN jsonb_build_object('status', 'limit', 'learning_day', v_day, 'used', v_used);
    END IF;

    -- 6. Progress row and answer event, in this transaction.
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
    FROM jsonb_populate_record(NULL::public.user_word_progress, p_progress) r
    ON CONFLICT (user_id, word_id) DO NOTHING;
    GET DIAGNOSTICS v_inserted = ROW_COUNT;
    IF v_inserted = 0 THEN
        RETURN jsonb_build_object('status', 'exists');
    END IF;

    INSERT INTO public.analytics_events (user_id, event, props, created_at)
    VALUES (p_user_id, 'answer_submitted',
            p_answer_props || jsonb_build_object(
                'word_id', p_word_id, 'new_word', true, 'local_date', to_char(v_day, 'YYYY-MM-DD'),
                'attempt_id', NULLIF(p_attempt_id, '')),
            now());

    RETURN jsonb_build_object('status', 'started', 'learning_day', v_day, 'used', v_used + 1);
END;
$$;

COMMENT ON FUNCTION public.start_new_word(TEXT, TEXT, DATE, INTEGER, JSONB, JSONB, TEXT) IS
    'Atomic daily new-word allowance: first scored answer on a word, under a per-user advisory lock. Returns {status: started|limit|exists|duplicate}. See migration 012.';

-- Only the API (service_role) may call it. The roles exist on Supabase; elsewhere
-- (a plain PostgreSQL test database) the grants are skipped.
REVOKE EXECUTE ON FUNCTION public.start_new_word(TEXT, TEXT, DATE, INTEGER, JSONB, JSONB, TEXT) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE EXECUTE ON FUNCTION public.start_new_word(TEXT, TEXT, DATE, INTEGER, JSONB, JSONB, TEXT) FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE EXECUTE ON FUNCTION public.start_new_word(TEXT, TEXT, DATE, INTEGER, JSONB, JSONB, TEXT) FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT EXECUTE ON FUNCTION public.start_new_word(TEXT, TEXT, DATE, INTEGER, JSONB, JSONB, TEXT) TO service_role';
    END IF;
END
$$;
