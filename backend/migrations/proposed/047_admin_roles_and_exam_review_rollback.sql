-- ============================================================
-- ROLLBACK for Migration 047 (Admin 2.0 in-app roles and persisted exam review)
-- ============================================================
-- * admin_role_assignments is dropped. Every assignment and removal was audited in admin_action_log (045)
--   before it happened, so the history survives. After rollback the API ignores in-app roles
--   (the store is unavailable, so only ADMIN_ROLES applies: fail closed for app-assigned roles).
-- * exam_review_decisions is dropped: it is the current state, derived from the events.
-- * exam_review_events is NOT dropped: it is review evidence. It is renamed to
--   exam_review_events_rolled_back_047 (still append-only, service_role SELECT only). Drop it manually
--   only after the owner has exported it.
-- Nothing outside these objects is touched.
-- ============================================================

DROP TABLE IF EXISTS public.admin_role_assignments;
DROP TABLE IF EXISTS public.exam_review_decisions;

DO $$
BEGIN
    IF to_regclass('public.exam_review_events') IS NOT NULL THEN
        IF to_regclass('public.exam_review_events_rolled_back_047') IS NOT NULL THEN
            RAISE EXCEPTION 'rollback 047: exam_review_events_rolled_back_047 already exists; export and drop it first'
                USING ERRCODE = '55000';
        END IF;
        ALTER TABLE public.exam_review_events RENAME TO exam_review_events_rolled_back_047;
        ALTER INDEX IF EXISTS public.exam_review_events_pkey RENAME TO exam_review_events_rolled_back_047_pkey;
        ALTER INDEX IF EXISTS public.exam_review_events_fp_idx RENAME TO exam_review_events_rb047_fp_idx;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            REVOKE INSERT ON TABLE public.exam_review_events_rolled_back_047 FROM service_role;
        END IF;
    END IF;
END
$$;
