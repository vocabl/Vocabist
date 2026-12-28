-- Functional verification for proposed migration 038 (Games Persistence Hardening).
DO $$
DECLARE
    col text;
BEGIN
    FOREACH col IN ARRAY ARRAY[
        'current_streak', 'completed_item_ids', 'payload',
        'answer_key', 'version', 'replayed_from_session_id', 'expires_at'
    ] LOOP
        IF NOT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'game_sessions' AND column_name = col
        ) THEN
            RAISE EXCEPTION 'Missing column game_sessions.%', col;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'game_attempts' AND column_name = 'idempotency_key'
    ) THEN
        RAISE EXCEPTION 'Missing column game_attempts.idempotency_key';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_indexes
        WHERE schemaname = 'public' AND indexname = 'game_attempts_session_idempotency_uidx'
    ) THEN
        RAISE EXCEPTION 'Missing unique index game_attempts_session_idempotency_uidx';
    END IF;

    IF has_table_privilege('anon', 'public.game_sessions', 'SELECT')
       OR has_table_privilege('authenticated', 'public.game_sessions', 'SELECT') THEN
        RAISE EXCEPTION 'anon/authenticated must not have SELECT on game_sessions';
    END IF;
END $$;
