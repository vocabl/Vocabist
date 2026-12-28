-- Migration 037 (proposed): Vocabist Games & Interactive Learning Ecosystem.
-- Additive, idempotent, backward-compatible. Do NOT apply to production or shared staging without owner authorization.
-- Depends: 002 (public.words), 003 (public.users)
-- Note: Does NOT modify public.increment_user_xp (unresolved owner-only RPC noted in migration 031).
--
-- Auth/RLS convention: matches migrations 003/004/019/033/034/035/036 (service_role only; direct anon/authenticated revoked).

CREATE TABLE IF NOT EXISTS public.game_sessions (
    id                  text PRIMARY KEY,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    game_id             text NOT NULL CHECK (game_id IN (
        'match_cards', 'memory_cards', 'speed_blitz',
        'word_builder', 'crossword', 'gravity_challenge'
    )),
    difficulty          text NOT NULL DEFAULT 'medium' CHECK (difficulty IN ('easy', 'medium', 'hard')),
    relaxed             boolean NOT NULL DEFAULT false,
    status              text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'completed', 'abandoned')),
    total_items         integer NOT NULL DEFAULT 0 CHECK (total_items >= 0),
    attempted_count     integer NOT NULL DEFAULT 0 CHECK (attempted_count >= 0),
    correct_count       integer NOT NULL DEFAULT 0 CHECK (correct_count >= 0),
    incorrect_count     integer NOT NULL DEFAULT 0 CHECK (incorrect_count >= 0),
    hints_used          integer NOT NULL DEFAULT 0 CHECK (hints_used >= 0),
    best_streak         integer NOT NULL DEFAULT 0 CHECK (best_streak >= 0),
    score               integer NOT NULL DEFAULT 0 CHECK (score >= 0),
    accuracy            numeric(5,2) NOT NULL DEFAULT 0 CHECK (accuracy >= 0 AND accuracy <= 100),
    avg_response_ms     integer NOT NULL DEFAULT 0 CHECK (avg_response_ms >= 0),
    duration_ms         integer NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    started_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    completed_at        timestamptz,
    CHECK (status <> 'completed' OR completed_at IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS game_sessions_user_started_idx
    ON public.game_sessions (user_id, started_at DESC);
CREATE INDEX IF NOT EXISTS game_sessions_user_game_idx
    ON public.game_sessions (user_id, game_id, status);

CREATE TABLE IF NOT EXISTS public.game_attempts (
    id                  text PRIMARY KEY,
    session_id          text NOT NULL REFERENCES public.game_sessions(id) ON DELETE CASCADE,
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    item_id             text NOT NULL,
    word_id             text REFERENCES public.words(id) ON DELETE SET NULL,
    correct             boolean NOT NULL,
    score_delta         integer NOT NULL DEFAULT 0,
    response_ms         integer NOT NULL DEFAULT 0 CHECK (response_ms >= 0),
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS game_attempts_session_created_idx
    ON public.game_attempts (session_id, created_at ASC);
CREATE INDEX IF NOT EXISTS game_attempts_user_word_idx
    ON public.game_attempts (user_id, word_id);

CREATE TABLE IF NOT EXISTS public.game_daily_challenges (
    user_id             text NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    challenge_date      date NOT NULL,
    game_id             text NOT NULL CHECK (game_id IN (
        'match_cards', 'memory_cards', 'speed_blitz',
        'word_builder', 'crossword', 'gravity_challenge'
    )),
    session_id          text REFERENCES public.game_sessions(id) ON DELETE SET NULL,
    completed_at        timestamptz,
    PRIMARY KEY (user_id, challenge_date)
);

ALTER TABLE public.game_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.game_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.game_daily_challenges ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.game_sessions FROM anon, authenticated;
REVOKE ALL ON public.game_attempts FROM anon, authenticated;
REVOKE ALL ON public.game_daily_challenges FROM anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.game_sessions TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.game_attempts TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.game_daily_challenges TO service_role;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'game_sessions' AND policyname = 'game_sessions_service_role') THEN
        CREATE POLICY game_sessions_service_role ON public.game_sessions
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'game_attempts' AND policyname = 'game_attempts_service_role') THEN
        CREATE POLICY game_attempts_service_role ON public.game_attempts
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'game_daily_challenges' AND policyname = 'game_daily_challenges_service_role') THEN
        CREATE POLICY game_daily_challenges_service_role ON public.game_daily_challenges
            FOR ALL TO service_role USING (true) WITH CHECK (true);
    END IF;
END $$;
