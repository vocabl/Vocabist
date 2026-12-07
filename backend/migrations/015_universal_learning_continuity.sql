-- ============================================================
-- MIGRATION 015: Universal learning continuity (server-side practice sessions)
-- Project  : Vocabist -> Supabase
-- Purpose  : A practice session started by /practice/start is stored on the
--            server (its ordered question snapshot, which items are answered or
--            skipped, status and a revision), so it can be resumed on any device
--            after an app restart, a reinstall or a new sign-in.
--            Answers and completion keep going through record_answer (013) and
--            complete_session (014); thin wrappers update the session row in the
--            same transaction.
-- Safety   : Additive: one new table, its indexes, six functions. No existing
--            table, row or function is changed. Safe to run more than once.
-- Depends  : 003 (users), 013 (record_answer), 014 (complete_session). Apply after
--            010-014.
-- Run via  : Supabase Dashboard -> SQL Editor, BEFORE deploying the API release
--            that calls these functions (docs/DAILY_PLAN.md, "Deployment order").
-- Rollback : the API release that uses this table must be rolled back first. The
--            table holds only resumable session state (answers, XP, streaks and
--            completions stay in their own tables), so it can then be left in place
--            unused. Do not drop it while that API release is running.
-- ============================================================

-- ------------------------------------------------------------
-- 015-guard. Dependency guard: stop before changing anything when an earlier
--       migration is missing (function bodies are not checked at creation).
-- ------------------------------------------------------------
DO $$
BEGIN
    IF to_regprocedure('public.record_answer(text,text,text,date,integer,integer,jsonb,jsonb,integer,boolean)') IS NULL THEN
        RAISE EXCEPTION 'migration 015: run 013 first (public.record_answer is missing)' USING ERRCODE = '55000';
    END IF;
    IF to_regprocedure('public.complete_session(text,text,date,boolean,integer,integer,integer,text,jsonb)') IS NULL THEN
        RAISE EXCEPTION 'migration 015: run 014 first (public.complete_session is missing)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------
-- 015a. learning_sessions: one row per practice session (same id as before:
--       "s<13-digit ms>_<8 hex>"). Answer outcomes, XP, streaks and completion
--       history stay where they are; this row only makes the session resumable.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.learning_sessions (
    session_id        TEXT        PRIMARY KEY CHECK (session_id ~ '^s[0-9]{13}_[0-9a-f]{8}$'),
    user_id           TEXT        NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    status            TEXT        NOT NULL DEFAULT 'active'
                                  CHECK (status IN ('active', 'completed', 'abandoned')),
    source            TEXT        NOT NULL CHECK (length(source) <= 40),
    ref               TEXT        CHECK (ref IS NULL OR length(ref) <= 2000),
    mode              TEXT        CHECK (mode IS NULL OR length(mode) <= 40),
    plan_date         DATE,
    learning_day      DATE        NOT NULL,
    timezone          TEXT        CHECK (timezone IS NULL OR length(timezone) <= 64),
    idempotency_key   TEXT        CHECK (idempotency_key IS NULL OR idempotency_key ~ '^[A-Za-z0-9_-]{8,64}$'),
    -- The ordered questions exactly as first issued (wording, options, order). The
    -- API never returns the correct answer of an unanswered item.
    questions         JSONB       NOT NULL CHECK (jsonb_typeof(questions) = 'array'),
    item_count        INTEGER     NOT NULL CHECK (item_count >= 1 AND item_count <= 100),
    -- position (text) -> {"correct", "word_id", "attempt_id"}: items with a recorded answer.
    answered          JSONB       NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(answered) = 'object'),
    answered_count    INTEGER     NOT NULL DEFAULT 0 CHECK (answered_count >= 0),
    -- positions passed without an answer (unscored step, new-word limit reached).
    skipped           INTEGER[]   NOT NULL DEFAULT '{}',
    revision          INTEGER     NOT NULL DEFAULT 1 CHECK (revision >= 1),
    completion        JSONB,      -- the stored completion result (complete_session)
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_activity_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at      TIMESTAMPTZ,
    abandoned_at      TIMESTAMPTZ
);

COMMENT ON TABLE public.learning_sessions IS
    'Resumable practice sessions (question snapshot, answered/skipped items, status, revision). Written only through the functions of migration 015.';

-- The most recent active session of a student (Home "Continue").
CREATE INDEX IF NOT EXISTS learning_sessions_user_activity_idx
    ON public.learning_sessions (user_id, status, last_activity_at DESC);

-- A retried /practice/start (same request id) returns the session it created.
CREATE UNIQUE INDEX IF NOT EXISTS learning_sessions_idempotency_unique
    ON public.learning_sessions (user_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- Server access only (service_role bypasses RLS); no client role may read or write.
ALTER TABLE public.learning_sessions ENABLE ROW LEVEL SECURITY;

-- ------------------------------------------------------------
-- 015b. Helpers.
-- ------------------------------------------------------------
-- The session as returned by the functions: everything except the question snapshot.
CREATE OR REPLACE FUNCTION public.learning_session_state(s public.learning_sessions)
RETURNS JSONB LANGUAGE sql IMMUTABLE
SET search_path = public, pg_temp
AS $$
    SELECT to_jsonb(s) - 'questions' - 'idempotency_key';
$$;

-- ------------------------------------------------------------
-- 015c. public.create_learning_session
--   Store a new session, or return the one already stored for the same request id
--   (or the same session id). Concurrent retries converge on one row.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.create_learning_session(
    p_user_id         TEXT,
    p_session_id      TEXT,
    p_idempotency_key TEXT,
    p_source          TEXT,
    p_ref             TEXT,
    p_mode            TEXT,
    p_plan_date       DATE,
    p_learning_day    DATE,
    p_timezone        TEXT,
    p_questions       JSONB
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_utc_today DATE := (now() AT TIME ZONE 'UTC')::date;
    v_id        TEXT;
    s           public.learning_sessions;
BEGIN
    IF p_user_id IS NULL OR p_user_id = '' THEN
        RAISE EXCEPTION 'create_learning_session: user is required' USING ERRCODE = '22023';
    END IF;
    IF p_learning_day IS NULL OR p_learning_day < v_utc_today - 1 OR p_learning_day > v_utc_today + 3 THEN
        RAISE EXCEPTION 'create_learning_session: learning day % is outside the allowed range', p_learning_day
            USING ERRCODE = '22023';
    END IF;
    IF p_questions IS NULL OR jsonb_typeof(p_questions) <> 'array'
       OR jsonb_array_length(p_questions) < 1 OR jsonb_array_length(p_questions) > 100 THEN
        RAISE EXCEPTION 'create_learning_session: 1 to 100 questions are required' USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.learning_sessions (session_id, user_id, source, ref, mode, plan_date, learning_day,
                                          timezone, idempotency_key, questions, item_count)
    VALUES (p_session_id, p_user_id, p_source, p_ref, p_mode, p_plan_date, p_learning_day,
            p_timezone, NULLIF(p_idempotency_key, ''), p_questions, jsonb_array_length(p_questions))
    ON CONFLICT DO NOTHING
    RETURNING session_id INTO v_id;

    IF v_id IS NOT NULL THEN
        SELECT * INTO s FROM public.learning_sessions WHERE session_id = v_id;
        RETURN jsonb_build_object('status', 'created', 'session', public.learning_session_state(s),
                                  'questions', s.questions);
    END IF;
    IF NULLIF(p_idempotency_key, '') IS NOT NULL THEN
        SELECT * INTO s FROM public.learning_sessions
        WHERE user_id = p_user_id AND idempotency_key = p_idempotency_key;
    END IF;
    IF s.session_id IS NULL THEN
        SELECT * INTO s FROM public.learning_sessions WHERE session_id = p_session_id AND user_id = p_user_id;
    END IF;
    IF s.session_id IS NULL THEN
        -- The session id exists for someone else (should never happen: ids are random).
        RAISE EXCEPTION 'create_learning_session: session id conflict' USING ERRCODE = '23505';
    END IF;
    RETURN jsonb_build_object('status', 'existing', 'session', public.learning_session_state(s),
                              'questions', s.questions);
END;
$$;

-- ------------------------------------------------------------
-- 015d. public.record_session_answer
--   One answer on item p_position of a stored session, in one transaction:
--     1. lock the session row (FOR UPDATE); it must belong to p_user_id
--     2. the item must be this word and mode, and the attempt id must be
--        "<session_id>:<position>" (the key the API issued for that item)
--     3. a finished session accepts no new answer (a repeat of an answered item
--        still returns its recorded result)
--     4. public.record_answer (013) records progress, the answer event and XP
--     5. recorded / duplicate -> the item is marked answered; limit -> skipped
--   Lock order: session row, then record_answer's locks (advisory, progress,
--   users, profiles). complete_learning_session uses the same order.
--   Answers on different items commute, so no expected revision is required;
--   a retry of an answered item is idempotent.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.record_session_answer(
    p_user_id              TEXT,
    p_session_id           TEXT,
    p_position             INTEGER,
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
    s          public.learning_sessions;
    v_item     JSONB;
    v_key      TEXT := p_position::text;
    v_already  BOOLEAN;
    r          JSONB;
    v_correct  BOOLEAN;
BEGIN
    SELECT * INTO s FROM public.learning_sessions
    WHERE session_id = p_session_id AND user_id = p_user_id
    FOR UPDATE;
    IF s.session_id IS NULL THEN
        RETURN jsonb_build_object('status', 'no_session');
    END IF;

    IF p_position IS NULL OR p_position < 0 OR p_position >= s.item_count THEN
        RETURN jsonb_build_object('status', 'mismatch', 'session', public.learning_session_state(s));
    END IF;
    v_item := s.questions -> p_position;
    IF v_item->>'word_id' IS DISTINCT FROM p_word_id
       OR v_item->>'mode' IS DISTINCT FROM p_answer_props->>'mode'
       OR p_attempt_id IS DISTINCT FROM (p_session_id || ':' || p_position) THEN
        RETURN jsonb_build_object('status', 'mismatch', 'session', public.learning_session_state(s));
    END IF;

    v_already := s.answered ? v_key;
    IF s.status <> 'active' AND NOT v_already THEN
        RETURN jsonb_build_object('status', 'session_closed', 'session', public.learning_session_state(s));
    END IF;

    r := public.record_answer(p_user_id, p_word_id, p_attempt_id, p_learning_day, p_daily_limit,
                              p_expected_times_seen, p_progress, p_answer_props, p_xp_gain, p_just_mastered);

    IF r->>'status' IN ('recorded', 'duplicate') THEN
        IF NOT v_already THEN
            v_correct := CASE WHEN r->>'status' = 'recorded' THEN (p_answer_props->>'correct')::boolean
                              ELSE (r->'prior'->>'correct')::boolean END;
            UPDATE public.learning_sessions SET
                answered = answered || jsonb_build_object(v_key, jsonb_build_object(
                    'correct', COALESCE(v_correct, false), 'word_id', p_word_id, 'attempt_id', p_attempt_id)),
                answered_count = answered_count + 1,
                skipped = array_remove(skipped, p_position),
                revision = revision + 1,
                last_activity_at = now()
            WHERE session_id = p_session_id
            RETURNING * INTO s;
        ELSE
            UPDATE public.learning_sessions SET last_activity_at = now()
            WHERE session_id = p_session_id RETURNING * INTO s;
        END IF;
    ELSIF r->>'status' = 'limit' AND NOT (p_position = ANY (s.skipped)) THEN
        UPDATE public.learning_sessions SET
            skipped = array_append(skipped, p_position), revision = revision + 1, last_activity_at = now()
        WHERE session_id = p_session_id
        RETURNING * INTO s;
    END IF;
    RETURN r || jsonb_build_object('session', public.learning_session_state(s));
END;
$$;

-- ------------------------------------------------------------
-- 015e. public.skip_session_item: pass an item without an answer (an unscored step,
--       or one the student skipped). Idempotent; an answered item is not changed.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.skip_session_item(
    p_user_id    TEXT,
    p_session_id TEXT,
    p_position   INTEGER
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    s public.learning_sessions;
BEGIN
    SELECT * INTO s FROM public.learning_sessions
    WHERE session_id = p_session_id AND user_id = p_user_id FOR UPDATE;
    IF s.session_id IS NULL THEN
        RETURN jsonb_build_object('status', 'no_session');
    END IF;
    IF p_position IS NULL OR p_position < 0 OR p_position >= s.item_count THEN
        RETURN jsonb_build_object('status', 'mismatch', 'session', public.learning_session_state(s));
    END IF;
    IF s.status <> 'active' THEN
        RETURN jsonb_build_object('status', 'session_closed', 'session', public.learning_session_state(s));
    END IF;
    IF NOT (s.answered ? p_position::text) AND NOT (p_position = ANY (s.skipped)) THEN
        UPDATE public.learning_sessions SET
            skipped = array_append(skipped, p_position), revision = revision + 1, last_activity_at = now()
        WHERE session_id = p_session_id RETURNING * INTO s;
    END IF;
    RETURN jsonb_build_object('status', 'ok', 'session', public.learning_session_state(s));
END;
$$;

-- ------------------------------------------------------------
-- 015f. public.abandon_learning_session: the student discards an unfinished
--       session (e.g. "Start new" instead of "Continue"). Requires the revision the
--       student saw, so a device with an old view cannot discard progress made
--       elsewhere ('conflict'). Answers, XP and streaks already recorded stay.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.abandon_learning_session(
    p_user_id           TEXT,
    p_session_id        TEXT,
    p_expected_revision INTEGER
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    s public.learning_sessions;
BEGIN
    SELECT * INTO s FROM public.learning_sessions
    WHERE session_id = p_session_id AND user_id = p_user_id FOR UPDATE;
    IF s.session_id IS NULL THEN
        RETURN jsonb_build_object('status', 'no_session');
    END IF;
    IF s.status <> 'active' THEN
        RETURN jsonb_build_object('status', s.status, 'session', public.learning_session_state(s));
    END IF;
    IF p_expected_revision IS NULL OR p_expected_revision <> s.revision THEN
        RETURN jsonb_build_object('status', 'conflict', 'session', public.learning_session_state(s));
    END IF;
    UPDATE public.learning_sessions SET
        status = 'abandoned', abandoned_at = now(), revision = revision + 1, last_activity_at = now()
    WHERE session_id = p_session_id RETURNING * INTO s;
    RETURN jsonb_build_object('status', 'abandoned', 'session', public.learning_session_state(s));
END;
$$;

-- ------------------------------------------------------------
-- 015g. public.complete_learning_session: public.complete_session (014) and, if the
--       session is stored, its row (status completed, the stored completion
--       result), in one transaction. Lock order: session row, then users and
--       profiles inside complete_session. Retries return the stored result.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.complete_learning_session(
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
    s       public.learning_sessions;
    r       JSONB;
    v_res   JSONB;
BEGIN
    SELECT * INTO s FROM public.learning_sessions
    WHERE session_id = p_session_id AND user_id = p_user_id FOR UPDATE;

    r := public.complete_session(p_user_id, p_session_id, p_learning_day, p_counted, p_answered,
                                 p_correct, p_duration_ms, p_source, p_result);
    v_res := COALESCE(r->'result', r->'prior'->'result');

    IF s.session_id IS NOT NULL THEN
        IF s.status <> 'completed' THEN
            UPDATE public.learning_sessions SET
                status = 'completed', completion = v_res,
                completed_at = COALESCE((v_res->>'completed_at')::timestamptz, now()),
                revision = revision + 1, last_activity_at = now()
            WHERE session_id = p_session_id RETURNING * INTO s;
        END IF;
        RETURN r || jsonb_build_object('session', public.learning_session_state(s));
    END IF;
    RETURN r;
END;
$$;

-- ------------------------------------------------------------
-- 015h. public.touch_learning_session: record that the student is back on this
--       session (server time). Written at most once a minute; no revision change.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.touch_learning_session(
    p_user_id    TEXT,
    p_session_id TEXT
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    s public.learning_sessions;
BEGIN
    UPDATE public.learning_sessions SET last_activity_at = now()
    WHERE session_id = p_session_id AND user_id = p_user_id
      AND status = 'active' AND last_activity_at < now() - interval '60 seconds';
    SELECT * INTO s FROM public.learning_sessions WHERE session_id = p_session_id AND user_id = p_user_id;
    IF s.session_id IS NULL THEN
        RETURN jsonb_build_object('status', 'no_session');
    END IF;
    RETURN jsonb_build_object('status', 'ok', 'session', public.learning_session_state(s), 'questions', s.questions);
END;
$$;

-- ------------------------------------------------------------
-- 015i. Only the API (service_role) may call them.
-- ------------------------------------------------------------
DO $$
DECLARE
    f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'public.learning_session_state(public.learning_sessions)',
        'public.create_learning_session(TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, DATE, DATE, TEXT, JSONB)',
        'public.record_session_answer(TEXT, TEXT, INTEGER, TEXT, TEXT, DATE, INTEGER, INTEGER, JSONB, JSONB, INTEGER, BOOLEAN)',
        'public.skip_session_item(TEXT, TEXT, INTEGER)',
        'public.abandon_learning_session(TEXT, TEXT, INTEGER)',
        'public.complete_learning_session(TEXT, TEXT, DATE, BOOLEAN, INTEGER, INTEGER, INTEGER, TEXT, JSONB)',
        'public.touch_learning_session(TEXT, TEXT)']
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
            EXECUTE 'GRANT ALL ON public.learning_sessions TO service_role';
        END IF;
    END LOOP;
END
$$;

-- Verification (read-only):
--   SELECT proname FROM pg_proc WHERE proname IN ('create_learning_session', 'record_session_answer',
--     'skip_session_item', 'abandon_learning_session', 'complete_learning_session', 'touch_learning_session');
--   SELECT count(*) FROM public.learning_sessions;
