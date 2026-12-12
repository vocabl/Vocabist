-- ============================================================
-- ROLLBACK of proposed migration 029 (durable AI operational state)
-- Removes every 029 function, so the API reports ai_state unavailable (it never falls back to files in
-- production), and KEEPS every row: each table is renamed to <name>_rolled_back_029 (RLS stays on, no client role
-- can read it). Refuses to run if a renamed table already exists, so a second rollback can never overwrite the
-- first one's rows.
-- Indexes and identity sequences are renamed with their tables (suffix _rb029), so a later re-apply of 029 creates
-- all of its own again.
-- To restore (docs/ai/H1_PRODUCTION_MIGRATION_AND_ROLLBACK_RUNBOOK.md, section 12): re-apply 029, then per table,
-- parents first (ai_budget_days before ai_budget_reservations):
--   INSERT INTO public.<t> SELECT * FROM public.<t>_rolled_back_029 ON CONFLICT DO NOTHING;
-- (ai_usage_events: list the columns without "day", which is generated), then move the identity sequences of
-- ai_settings_audit and ai_monitor_history past the restored ids with setval(pg_get_serial_sequence(...), max(id)).
-- Run via the Supabase SQL editor in one transaction. Idempotent: nothing to do -> no-op.
-- ============================================================

DROP FUNCTION IF EXISTS public.ai_state_probe();
DROP FUNCTION IF EXISTS public.ai_setting_put(text, jsonb, bigint, text, text);
DROP FUNCTION IF EXISTS public.ai_setting_delete(text, bigint, text, text);
DROP FUNCTION IF EXISTS public.ai_settings_list(text);
DROP FUNCTION IF EXISTS public.ai_settings_audit_list(text, integer);
DROP FUNCTION IF EXISTS public.ai_budget_reserve(uuid, text, bigint, bigint, text, integer, text, date);
DROP FUNCTION IF EXISTS public.ai_budget_finalize(uuid, text, bigint, boolean, jsonb);
DROP FUNCTION IF EXISTS public.ai_budget_expire(integer);
DROP FUNCTION IF EXISTS public.ai_budget_status(date);
DROP FUNCTION IF EXISTS public.ai_usage_record(jsonb);
DROP FUNCTION IF EXISTS public.ai_usage_summary(text, timestamptz);
DROP FUNCTION IF EXISTS public.ai_usage_recent(text, timestamptz, integer);
DROP FUNCTION IF EXISTS public.ai_usage_forget_user(text);
DROP FUNCTION IF EXISTS public.ai_usage_prune(integer, integer);
DROP FUNCTION IF EXISTS public.ai_model_record(text, boolean, integer, text, text, boolean, integer);
DROP FUNCTION IF EXISTS public.ai_circuit_try_probe(text, text, integer);
DROP FUNCTION IF EXISTS public.ai_model_runtime_list();
DROP FUNCTION IF EXISTS public.ai_circuit_reset(text);
DROP FUNCTION IF EXISTS public.ai_monitor_state_list();
DROP FUNCTION IF EXISTS public.ai_monitor_state_save(jsonb);
DROP FUNCTION IF EXISTS public.ai_monitor_history_add(jsonb);
DROP FUNCTION IF EXISTS public.ai_monitor_history_list(text, integer);
DROP FUNCTION IF EXISTS public.ai_monitor_prune(integer, integer);
DROP FUNCTION IF EXISTS public.ai_lease_acquire(text, text, integer);
DROP FUNCTION IF EXISTS public.ai_lease_release(text, text);
DROP FUNCTION IF EXISTS public.ai_lease_get(text);
DROP FUNCTION IF EXISTS public.ai__usage_insert(jsonb, bigint, uuid);
DROP FUNCTION IF EXISTS public.ai__require(boolean, text);
DROP FUNCTION IF EXISTS public.ai__looks_secret(text);
DROP FUNCTION IF EXISTS public.ai__today();
DROP FUNCTION IF EXISTS public.ai__valid_actor(text);
DROP FUNCTION IF EXISTS public.ai__valid_name(text);

DO $$
DECLARE
    t TEXT;
    i NAME;
BEGIN
    -- children before parents is not needed for a rename; check every target name first
    FOREACH t IN ARRAY ARRAY['ai_settings', 'ai_settings_audit', 'ai_usage_events', 'ai_budget_days',
                             'ai_budget_reservations', 'ai_model_runtime', 'ai_monitor_state', 'ai_monitor_history',
                             'ai_leases'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL AND to_regclass('public.' || t || '_rolled_back_029') IS NOT NULL THEN
            RAISE EXCEPTION 'public.%_rolled_back_029 already exists: an earlier rollback''s rows are there; restore or '
                            'archive them first', t;
        END IF;
    END LOOP;
    FOREACH t IN ARRAY ARRAY['ai_settings', 'ai_settings_audit', 'ai_usage_events', 'ai_budget_days',
                             'ai_budget_reservations', 'ai_model_runtime', 'ai_monitor_state', 'ai_monitor_history',
                             'ai_leases'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL THEN
            -- indexes and identity sequences keep their names across a table rename; rename them too, or a later
            -- re-apply of 029 ("CREATE INDEX IF NOT EXISTS <name>") would find the old name and create nothing
            FOR i IN SELECT ic.relname FROM pg_index x JOIN pg_class ic ON ic.oid = x.indexrelid
                      WHERE x.indrelid = ('public.' || t)::regclass LOOP
                EXECUTE format('ALTER INDEX public.%I RENAME TO %I', i, left(i, 50) || '_rb029');
            END LOOP;
            FOR i IN SELECT s.relname FROM pg_depend d JOIN pg_class s ON s.oid = d.objid AND s.relkind = 'S'
                      WHERE d.refobjid = ('public.' || t)::regclass AND d.deptype IN ('a', 'i') LOOP
                EXECUTE format('ALTER SEQUENCE public.%I RENAME TO %I', i, left(i, 50) || '_rb029');
            END LOOP;
            EXECUTE format('ALTER TABLE public.%I RENAME TO %I', t, t || '_rolled_back_029');
        END IF;
    END LOOP;
END
$$;

NOTIFY pgrst, 'reload schema';
