-- ============================================================
-- ROLLBACK for Migration 046 (Admin 2.0 platform features)
-- ============================================================
-- * admin_metrics() is dropped (it reads data, holds none).
-- * platform_flags is dropped: every flag then falls back to its default in code (admin_platform.FLAG_CATALOGUE);
--   the history of flag changes stays in admin_action_log (045).
-- * announcements, support_cases and support_case_notes are KEPT, renamed with a _rolled_back_046 suffix and
--   without service_role write access, so no support note or announcement text is lost. Drop them manually
--   only after the owner has exported them.
-- ============================================================

DROP FUNCTION IF EXISTS public.admin_metrics(date, date);
DROP TABLE IF EXISTS public.platform_flags;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['support_case_notes', 'support_cases', 'announcements'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL THEN
            IF to_regclass('public.' || t || '_rolled_back_046') IS NOT NULL THEN
                RAISE EXCEPTION 'rollback 046: %_rolled_back_046 already exists; export and drop it first', t
                    USING ERRCODE = '55000';
            END IF;
            EXECUTE format('ALTER TABLE public.%I RENAME TO %I', t, t || '_rolled_back_046');
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                EXECUTE format('REVOKE INSERT, UPDATE, DELETE ON TABLE public.%I FROM service_role', t || '_rolled_back_046');
            END IF;
        END IF;
    END LOOP;
END
$$;
