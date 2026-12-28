-- Migration 038 (proposed): Games Persistence Hardening (multi-worker & restart-safe state).
-- Additive, idempotent, backward-compatible extension of proposed Migration 037.
-- Does NOT modify Migration 037 retrospectively or touch public.increment_user_xp (migration 031).
-- Do NOT apply to production or shared staging without owner authorization.
-- Depends: 037 (public.game_sessions, public.game_attempts)

ALTER TABLE public.game_sessions
    ADD COLUMN IF NOT EXISTS current_streak integer NOT NULL DEFAULT 0 CHECK (current_streak >= 0),
    ADD COLUMN IF NOT EXISTS completed_item_ids jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS answer_key jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    ADD COLUMN IF NOT EXISTS replayed_from_session_id text REFERENCES public.game_sessions(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS expires_at timestamptz;

ALTER TABLE public.game_sessions
    DROP CONSTRAINT IF EXISTS game_sessions_completed_item_ids_array_chk,
    ADD CONSTRAINT game_sessions_completed_item_ids_array_chk
        CHECK (jsonb_typeof(completed_item_ids) = 'array');

ALTER TABLE public.game_sessions
    DROP CONSTRAINT IF EXISTS game_sessions_payload_obj_chk,
    ADD CONSTRAINT game_sessions_payload_obj_chk
        CHECK (jsonb_typeof(payload) = 'object');

ALTER TABLE public.game_sessions
    DROP CONSTRAINT IF EXISTS game_sessions_answer_key_obj_chk,
    ADD CONSTRAINT game_sessions_answer_key_obj_chk
        CHECK (jsonb_typeof(answer_key) = 'object');

ALTER TABLE public.game_attempts
    ADD COLUMN IF NOT EXISTS idempotency_key text,
    ADD COLUMN IF NOT EXISTS response_payload jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE public.game_attempts
    DROP CONSTRAINT IF EXISTS game_attempts_response_payload_obj_chk,
    ADD CONSTRAINT game_attempts_response_payload_obj_chk
        CHECK (jsonb_typeof(response_payload) = 'object');

-- Guarantee duplicate retries with the same idempotency_key inside a session never insert twice
CREATE UNIQUE INDEX IF NOT EXISTS game_attempts_session_idempotency_uidx
    ON public.game_attempts (session_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- Fast lookup for recent completed sessions & stats pagination
CREATE INDEX IF NOT EXISTS game_sessions_user_status_completed_idx
    ON public.game_sessions (user_id, status, completed_at DESC);

-- Re-assert strict service_role-only RLS boundary (no direct anon/authenticated access)
ALTER TABLE public.game_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.game_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.game_daily_challenges ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.game_sessions FROM anon, authenticated;
REVOKE ALL ON public.game_attempts FROM anon, authenticated;
REVOKE ALL ON public.game_daily_challenges FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.game_sessions TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.game_attempts TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.game_daily_challenges TO service_role;
