-- Rollback for proposed migration 038: Games Persistence Hardening.
DROP INDEX IF EXISTS public.game_sessions_user_status_completed_idx;
DROP INDEX IF EXISTS public.game_attempts_session_idempotency_uidx;

ALTER TABLE public.game_attempts
    DROP CONSTRAINT IF EXISTS game_attempts_response_payload_obj_chk,
    DROP COLUMN IF EXISTS response_payload,
    DROP COLUMN IF EXISTS idempotency_key;

ALTER TABLE public.game_sessions
    DROP CONSTRAINT IF EXISTS game_sessions_answer_key_obj_chk,
    DROP CONSTRAINT IF EXISTS game_sessions_payload_obj_chk,
    DROP CONSTRAINT IF EXISTS game_sessions_completed_item_ids_array_chk,
    DROP COLUMN IF EXISTS expires_at,
    DROP COLUMN IF EXISTS replayed_from_session_id,
    DROP COLUMN IF EXISTS version,
    DROP COLUMN IF EXISTS answer_key,
    DROP COLUMN IF EXISTS payload,
    DROP COLUMN IF EXISTS completed_item_ids,
    DROP COLUMN IF EXISTS current_streak;
