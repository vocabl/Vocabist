-- ============================================================
-- MIGRATION 017: FSRS-6 review state, skill evidence and the Smart Review queue
-- Project  : Vocabist -> Supabase
-- Purpose  : * user_word_progress gets the FSRS-6 memory state (stability,
--              difficulty, state, reps, lapses), the scheduler version, per-skill
--              evidence (recognition / recall / context / listening) and the time a
--              word was first mastered (historical mastery; status stays current).
--            * public.record_answer (013) is replaced with the SAME signature; it now
--              also writes those columns. public.record_session_answer (015) calls it
--              unchanged.
--            * public.review_queue / public.review_counts: due words in SQL, bounded,
--              ordered by FSRS-6 retrievability; mastered words stay in review as
--              capped maintenance (they were excluded before).
-- Safety   : Additive (nullable or defaulted columns, one index, functions).
--            Backfill (rows with scheduler_version NULL only, so a second run changes
--            nothing): stability = old interval in days (min 1), difficulty = 1 + 9 x old
--            difficulty, state Review, next_review_at KEPT (nobody is reset to NEW and
--            no word becomes due because of this migration), skill counts from the
--            recorded answer events, MASTERED rows keep MASTERED (skills.legacy_mastered)
--            until their first miss.
--            The API release that calls review_queue must be deployed AFTER this
--            migration; the current API keeps working with it (record_answer ignores
--            no input it used to accept and keeps columns it is not sent).
-- Depends  : 004, 006, 012, 013, 015
-- Run via  : Supabase Dashboard -> SQL Editor, BEFORE deploying the matching API
--            release (docs/SMART_REVIEW.md). Safe to run more than once.
-- Rollback : roll the API back first; then re-run 013's record_answer definition.
--            The columns can stay (older code never reads them).
-- ============================================================

-- ------------------------------------------------------------
-- 017-guard. Dependency guard: stop before changing anything when an earlier
--       migration is missing (function bodies are not checked at creation).
-- ------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'user_word_progress' AND column_name = 'first_learning_day') THEN
        RAISE EXCEPTION 'migration 017: run 012 first (user_word_progress.first_learning_day is missing)' USING ERRCODE = '55000';
    END IF;
    IF to_regprocedure('public.record_answer(text,text,text,date,integer,integer,jsonb,jsonb,integer,boolean)') IS NULL THEN
        RAISE EXCEPTION 'migration 017: run 013 first (public.record_answer is missing)' USING ERRCODE = '55000';
    END IF;
    IF to_regclass('public.learning_sessions') IS NULL THEN
        RAISE EXCEPTION 'migration 017: run 015 first (public.learning_sessions is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 017a. Columns
-- ------------------------------------------------------------
ALTER TABLE public.user_word_progress
    ADD COLUMN IF NOT EXISTS srs_stability     DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS srs_difficulty    DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS srs_state         SMALLINT,
    ADD COLUMN IF NOT EXISTS srs_reps          INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS srs_lapses        INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS scheduler_version SMALLINT,
    ADD COLUMN IF NOT EXISTS skills            JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS first_mastered_at TIMESTAMPTZ;

COMMENT ON COLUMN public.user_word_progress.srs_stability IS
    'FSRS-6 stability in days (days until predicted recall falls to 90 %). smart_review.py.';
COMMENT ON COLUMN public.user_word_progress.srs_difficulty IS 'FSRS-6 difficulty, 1 (easy) to 10 (hard).';
COMMENT ON COLUMN public.user_word_progress.srs_state IS 'FSRS state: 1 Learning, 2 Review, 3 Relearning.';
COMMENT ON COLUMN public.user_word_progress.scheduler_version IS
    '1 = memory state estimated from the pre-FSRS engine by migration 017; 2 = updated by FSRS-6.';
COMMENT ON COLUMN public.user_word_progress.skills IS
    'Correct answers per skill {recognition, recall, context, listening}, gap_success (correct after >= 14 days), legacy_mastered.';
COMMENT ON COLUMN public.user_word_progress.first_mastered_at IS
    'When the word first reached MASTERED (historical; never cleared). status is the current state.';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'uwp_srs_bounds') THEN
        ALTER TABLE public.user_word_progress ADD CONSTRAINT uwp_srs_bounds CHECK (
            (srs_stability IS NULL OR (srs_stability > 0 AND srs_stability <= 1000000))
            AND (srs_difficulty IS NULL OR srs_difficulty BETWEEN 1 AND 10)
            AND (srs_state IS NULL OR srs_state IN (1, 2, 3))
            AND srs_reps >= 0 AND srs_lapses >= 0
            AND (scheduler_version IS NULL OR scheduler_version IN (1, 2))
            AND jsonb_typeof(skills) = 'object');
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 017b. Backfill (only rows never touched by 017 or FSRS-6)
-- ------------------------------------------------------------
WITH ev AS (
    SELECT e.user_id, e.props->>'word_id' AS word_id,
           count(*) FILTER (WHERE e.props->>'mode' IN ('spelling', 'definition_recall', 'listening_spelling')) AS recall,
           count(*) FILTER (WHERE e.props->>'mode' IN ('fill_blank', 'sentence_completion', 'context_choice', 'word_usage')) AS context,
           count(*) FILTER (WHERE e.props->>'mode' IN ('listening_choice', 'listening_spelling')) AS listening,
           count(*) FILTER (WHERE COALESCE(e.props->>'mode', '') NOT IN (
               'spelling', 'definition_recall', 'listening_spelling',
               'fill_blank', 'sentence_completion', 'context_choice', 'word_usage')) AS recognition
    FROM public.analytics_events e
    WHERE e.event = 'answer_submitted' AND e.props->>'correct' = 'true' AND e.props ? 'word_id'
    GROUP BY 1, 2
)
UPDATE public.user_word_progress p SET
    srs_stability     = GREATEST(p.review_interval, 1)::double precision,
    srs_difficulty    = LEAST(GREATEST(1 + 9 * LEAST(GREATEST(p.difficulty, 0), 1), 1), 10)::double precision,
    srs_state         = 2,
    srs_reps          = p.times_seen,
    srs_lapses        = 0,
    scheduler_version = 1,
    skills            = p.skills || jsonb_build_object(
                            'recognition', COALESCE(ev.recognition, 0),
                            'recall', COALESCE(ev.recall, 0),
                            'context', COALESCE(ev.context, 0),
                            'listening', COALESCE(ev.listening, 0),
                            'legacy_mastered', p.status = 'MASTERED'),
    -- last_reviewed_at first: updated_at is rewritten by the 007 trigger on every
    -- UPDATE (012's backfill included), so it may hold the migration time
    first_mastered_at = CASE WHEN p.status = 'MASTERED'
                             THEN COALESCE(p.first_mastered_at, p.last_reviewed_at, p.updated_at, now())
                             ELSE p.first_mastered_at END,
    -- kept when set; a row with no date gets one interval after its last review
    next_review_at    = COALESCE(p.next_review_at,
                                 COALESCE(p.last_reviewed_at, p.updated_at, now())
                                 + make_interval(days => GREATEST(p.review_interval, 1)))
FROM public.user_word_progress p0
LEFT JOIN ev ON ev.user_id = p0.user_id AND ev.word_id = p0.word_id
WHERE p.id = p0.id AND p.scheduler_version IS NULL AND p.times_seen > 0;

-- ------------------------------------------------------------
-- 017c. Due-date index for every status (007's uwp_review_queue_idx excludes
--       MASTERED, so it cannot serve maintenance review). Kept: older code uses it.
-- ------------------------------------------------------------
CREATE INDEX IF NOT EXISTS uwp_due_all_idx
    ON public.user_word_progress (user_id, next_review_at);

-- ------------------------------------------------------------
-- 017d. public.record_answer: 013's function, same signature and behaviour, plus
--       the 017 columns in its UPDATE and INSERT lists.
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
            -- 017: FSRS-6 memory state and skill evidence (kept when an older API sends none)
            srs_stability = COALESCE(r.srs_stability, p.srs_stability),
            srs_difficulty = COALESCE(r.srs_difficulty, p.srs_difficulty),
            srs_state = COALESCE(r.srs_state, p.srs_state),
            srs_reps = COALESCE(r.srs_reps, p.srs_reps),
            srs_lapses = COALESCE(r.srs_lapses, p.srs_lapses),
            scheduler_version = COALESCE(r.scheduler_version, p.scheduler_version),
            skills = COALESCE(r.skills, p.skills),
            first_mastered_at = COALESCE(p.first_mastered_at, r.first_mastered_at),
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
            last_reason_codes, created_at, updated_at, first_learning_day,
            srs_stability, srs_difficulty, srs_state, srs_reps, srs_lapses, scheduler_version,
            skills, first_mastered_at)
        SELECT p_user_id, p_word_id,
               COALESCE(r.status, 'NEW'), COALESCE(r.mastery_score, 0), COALESCE(r.confidence_score, 0),
               COALESCE(r.difficulty, 0), COALESCE(r.times_seen, 0), COALESCE(r.times_correct, 0),
               COALESCE(r.times_wrong, 0), COALESCE(r.consecutive_correct, 0), COALESCE(r.review_interval, 0),
               r.last_reviewed_at, r.next_review_at, COALESCE(r.average_response_time, 0),
               COALESCE(r.recent_results, '{}'), COALESCE(r.last_reason_codes, '{}'),
               COALESCE(r.created_at, now()), r.updated_at, v_day,
               r.srs_stability, r.srs_difficulty, r.srs_state, COALESCE(r.srs_reps, 0),
               COALESCE(r.srs_lapses, 0), r.scheduler_version, COALESCE(r.skills, '{}'::jsonb),
               r.first_mastered_at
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
    'One scored answer in one transaction: progress (with the FSRS-6 state of migration 017), answer event (XP ledger row, unique per attempt id), XP balance, daily new-word allowance. Returns {status: recorded|duplicate|stale|limit}. See migrations 013 and 017.';

-- ------------------------------------------------------------
-- 017e. FSRS-6 retrievability, same formula as fsrs_scheduler.Scheduler.retrievability
--       with the default decay w20 = 0.1542: R = (1 + F * t / S) ^ -0.1542,
--       F = 0.9 ^ (1 / -0.1542) - 1, t = whole days since the last review.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.fsrs_retrievability(
    p_stability DOUBLE PRECISION, p_last_review TIMESTAMPTZ, p_now TIMESTAMPTZ
) RETURNS DOUBLE PRECISION
LANGUAGE sql IMMUTABLE PARALLEL SAFE
SET search_path = public, pg_temp
AS $$
    SELECT CASE
        WHEN p_stability IS NULL OR p_stability <= 0 OR p_last_review IS NULL THEN 0::double precision
        ELSE power(1 + (power(0.9::double precision, 1 / -0.1542::double precision) - 1)
                       * GREATEST(floor(extract(epoch FROM (p_now - p_last_review)) / 86400), 0)
                       / p_stability,
                   -0.1542::double precision)
    END
$$;

-- ------------------------------------------------------------
-- 017f. public.review_queue: due words for one student, at most p_limit rows from
--       p_offset, lowest predicted recall first (then longest waiting, then word id in
--       byte order).
--       MASTERED words are maintenance review: at most p_maintenance_cap of them
--       (the cap applies before paging). Same order as smart_review.build_queue.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.review_queue(
    p_user_id          TEXT,
    p_now              TIMESTAMPTZ,
    p_limit            INTEGER,
    p_offset           INTEGER DEFAULT 0,
    p_maintenance_cap  INTEGER DEFAULT 5
) RETURNS SETOF public.user_word_progress
LANGUAGE plpgsql STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' OR p_now IS NULL THEN
        RAISE EXCEPTION 'review_queue: user and time are required' USING ERRCODE = '22023';
    END IF;
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 500 OR p_offset IS NULL OR p_offset < 0 OR p_offset > 100000
       OR p_maintenance_cap IS NULL OR p_maintenance_cap < 0 OR p_maintenance_cap > 500 THEN
        RAISE EXCEPTION 'review_queue: limit 1-500, offset 0-100000, maintenance cap 0-500' USING ERRCODE = '22023';
    END IF;
    RETURN QUERY
    WITH due AS (
        SELECT p.id, p.word_id, p.next_review_at, p.status = 'MASTERED' AS maint,
               round(public.fsrs_retrievability(
                   COALESCE(p.srs_stability, GREATEST(p.review_interval, 1)::double precision),
                   p.last_reviewed_at, p_now)::numeric, 9) AS r
        FROM public.user_word_progress p
        WHERE p.user_id = p_user_id AND p.next_review_at <= p_now
    ), ranked AS (
        SELECT d.*, row_number() OVER (PARTITION BY d.maint ORDER BY d.r, d.next_review_at, d.word_id COLLATE "C") AS rn
        FROM due d
    ), picked AS (
        SELECT k.id, k.r, k.next_review_at, k.word_id
        FROM ranked k
        WHERE NOT k.maint OR k.rn <= p_maintenance_cap
        ORDER BY k.r, k.next_review_at, k.word_id COLLATE "C"
        LIMIT p_limit OFFSET p_offset
    )
    SELECT p.* FROM picked k JOIN public.user_word_progress p ON p.id = k.id
    ORDER BY k.r, k.next_review_at, k.word_id COLLATE "C";
END;
$$;

-- ------------------------------------------------------------
-- 017g. public.review_counts: the numbers shown next to Smart Review
--       (smart_review.breakdown). due = still-learning words due + mastered words
--       due up to p_maintenance_max.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.review_counts(
    p_user_id          TEXT,
    p_now              TIMESTAMPTZ,
    p_maintenance_max  INTEGER DEFAULT 5
) RETURNS JSONB
LANGUAGE plpgsql STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_learning INTEGER;
    v_maint    INTEGER;
    v_overdue  INTEGER;
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' OR p_now IS NULL
       OR p_maintenance_max IS NULL OR p_maintenance_max < 0 OR p_maintenance_max > 500 THEN
        RAISE EXCEPTION 'review_counts: invalid arguments' USING ERRCODE = '22023';
    END IF;
    SELECT count(*) FILTER (WHERE p.status <> 'MASTERED'),
           count(*) FILTER (WHERE p.status = 'MASTERED'),
           count(*) FILTER (WHERE p.status <> 'MASTERED' AND p.next_review_at <= p_now - interval '1 day')
      INTO v_learning, v_maint, v_overdue
    FROM public.user_word_progress p
    WHERE p.user_id = p_user_id AND p.next_review_at <= p_now;
    RETURN jsonb_build_object(
        'status', 'ok',
        'due', v_learning + LEAST(v_maint, p_maintenance_max),
        'learning_due', v_learning,
        'maintenance_due', v_maint,
        'maintenance_today', LEAST(v_maint, p_maintenance_max),
        'overdue', v_overdue);
END;
$$;

-- ------------------------------------------------------------
-- 017h. Only the API (service_role) may call them.
-- ------------------------------------------------------------
DO $$
DECLARE
    f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'public.record_answer(TEXT, TEXT, TEXT, DATE, INTEGER, INTEGER, JSONB, JSONB, INTEGER, BOOLEAN)',
        'public.review_queue(TEXT, TIMESTAMPTZ, INTEGER, INTEGER, INTEGER)',
        'public.review_counts(TEXT, TIMESTAMPTZ, INTEGER)',
        'public.fsrs_retrievability(DOUBLE PRECISION, TIMESTAMPTZ, TIMESTAMPTZ)']
    LOOP
        EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM PUBLIC';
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
