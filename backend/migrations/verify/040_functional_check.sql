-- Functional verification for proposed Migration 040 (Offline Learning & Cross-Device Sync).
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'user_devices',
        'sync_operations',
        'sync_conflicts',
        'offline_review_events'
    ] LOOP
        IF to_regclass('public.' || t) IS NULL THEN
            RAISE EXCEPTION 'Missing table public.%', t;
        END IF;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass) THEN
            RAISE EXCEPTION 'RLS not enabled on public.%', t;
        END IF;
        IF has_table_privilege('anon', 'public.' || t, 'SELECT')
           OR has_table_privilege('authenticated', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION 'anon/authenticated must not have SELECT on public.%', t;
        END IF;
        IF NOT has_table_privilege('service_role', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION 'service_role missing SELECT on public.%', t;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'sync_operations_user_idempotency_uidx'
    ) THEN
        RAISE EXCEPTION 'Missing unique constraint sync_operations_user_idempotency_uidx';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'offline_review_events_user_idempotency_uidx'
    ) THEN
        RAISE EXCEPTION 'Missing unique constraint offline_review_events_user_idempotency_uidx';
    END IF;
END $$;
