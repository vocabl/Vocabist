-- ============================================================
-- ROLLBACK for Migration 045 (Admin 2.0 security foundation)
-- ============================================================
-- * admin_step_up_grants is dropped: grants live at most 10 minutes and hold no history.
-- * admin_action_log is NOT dropped: it is audit evidence. It is renamed to
--   admin_action_log_rolled_back_045 (still append-only, still service_role SELECT only), so the API
--   stops writing to it (its writes then fall back to the log, or refuse sensitive actions with 503)
--   and re-applying 045 creates a new, empty admin_action_log. Drop the renamed table manually only
--   after the owner has exported it.
-- * The view admin_audit_unified is dropped.
-- Nothing outside these objects is touched.
-- ============================================================

DROP VIEW IF EXISTS public.admin_audit_unified;
DROP TABLE IF EXISTS public.admin_step_up_grants;

DO $$
BEGIN
    IF to_regclass('public.admin_action_log') IS NOT NULL THEN
        IF to_regclass('public.admin_action_log_rolled_back_045') IS NOT NULL THEN
            RAISE EXCEPTION 'rollback 045: admin_action_log_rolled_back_045 already exists; export and drop it first'
                USING ERRCODE = '55000';
        END IF;
        ALTER TABLE public.admin_action_log RENAME TO admin_action_log_rolled_back_045;
        ALTER INDEX IF EXISTS public.admin_action_log_pkey RENAME TO admin_action_log_rolled_back_045_pkey;
        ALTER INDEX IF EXISTS public.admin_action_log_at_idx RENAME TO admin_action_log_rb045_at_idx;
        ALTER INDEX IF EXISTS public.admin_action_log_actor_idx RENAME TO admin_action_log_rb045_actor_idx;
        ALTER INDEX IF EXISTS public.admin_action_log_subject_idx RENAME TO admin_action_log_rb045_subject_idx;
        ALTER INDEX IF EXISTS public.admin_action_log_action_idx RENAME TO admin_action_log_rb045_action_idx;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            REVOKE INSERT ON TABLE public.admin_action_log_rolled_back_045 FROM service_role;
        END IF;
    END IF;
END
$$;
