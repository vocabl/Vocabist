-- ============================================================
-- MIGRATION 047 (PROPOSED): Admin 2.0 in-app roles and persisted exam review
-- Project  : Vocabist -> Supabase (STAGING/PROD ONLY WITH OWNER APPROVAL)
-- Blueprint: docs/ADMIN_2_0_AUDIT_AND_BLUEPRINT.md, SC-07 (exam review) and SC-08 (in-app roles)
--
-- Creates:
--   1. public.admin_role_assignments: roles a super_admin assigned in the admin console (SC-08).
--      * Used by the API only when ADMIN_IN_APP_ROLES=true. ADMIN_ROLES (environment) stays the
--        bootstrap and break-glass layer and is never written from the app.
--      * super_admin can never be stored here (CHECK): super_admin exists only in ADMIN_ROLES.
--      * One row per administrator; removal deletes the row. The history is the append-only
--        admin_action_log (045, action admin.roles.*) written before every change.
--      * ON DELETE CASCADE from users: a deleted account keeps no role.
--   2. public.exam_review_decisions: the current human review decision per exam dataset item (SC-07).
--      * Keyed by the item fingerprint the API computes from the versioned dataset
--        (indian_exam_content.content_fingerprint); content_hash binds the decision to the exact item
--        text, so a changed item is shown as needing review again.
--      * source_type / license_status are copied by the API from the server's own dataset, never
--        from a request, and the same approval CHECKs as migration 035 apply.
--   3. public.exam_review_events: append-only history of every decision (trigger refuses
--      UPDATE, DELETE and TRUNCATE, as for admin_action_log).
--
-- Safety   : Additive. Changes no existing table, row, function or privilege. Does not touch
--            users.xp, users.tier, FSRS columns, entitlements, AI settings, content or learner data.
--            Learner-facing exam content is unchanged: it still reads only the versioned dataset.
-- Depends  : 003 (users), 045 (admin_action_log, used by the API for the required audit rows)
-- Rollback : backend/migrations/proposed/047_admin_roles_and_exam_review_rollback.sql
-- Verify   : backend/migrations/verify/047_functional_check.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'migration 047: public.users missing (apply 003 first)' USING ERRCODE = '55000';
    END IF;
    IF to_regclass('public.admin_action_log') IS NULL THEN
        RAISE EXCEPTION 'migration 047: public.admin_action_log missing (apply 045 first)' USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------------ admin_role_assignments
CREATE TABLE IF NOT EXISTS public.admin_role_assignments (
    user_id      TEXT        PRIMARY KEY REFERENCES public.users (user_id) ON DELETE CASCADE,
    roles        TEXT[]      NOT NULL
                             CHECK (cardinality(roles) BETWEEN 1 AND 7)
                             CHECK (roles <@ ARRAY['platform_ops', 'content_publisher', 'content_editor', 'support',
                                                   'billing_admin', 'moderator', 'analyst']::text[]),
    version      INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    assigned_by  TEXT        NOT NULL CHECK (length(assigned_by) BETWEEN 1 AND 128),
    reason       TEXT        NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (assigned_by <> user_id)
);

ALTER TABLE public.admin_role_assignments ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.admin_role_assignments FROM PUBLIC;

-- ------------------------------------------------------------------ exam_review_decisions
CREATE TABLE IF NOT EXISTS public.exam_review_decisions (
    fingerprint     TEXT        PRIMARY KEY CHECK (fingerprint ~ '^[0-9a-f]{16,64}$'),
    dataset_id      TEXT        NOT NULL CHECK (length(dataset_id) BETWEEN 1 AND 80),
    content_hash    TEXT        NOT NULL CHECK (content_hash ~ '^eh1:[0-9a-f]{64}$'),
    exam_slug       TEXT        NOT NULL CHECK (length(exam_slug) BETWEEN 1 AND 60),
    source_id       TEXT        NOT NULL CHECK (length(source_id) BETWEEN 1 AND 120),
    source_type     TEXT        NOT NULL CHECK (source_type IN (
        'official_syllabus', 'official_historical_paper', 'licensed_material', 'editorial_practice',
        'ai_generated_practice', 'unverified_research_lead')),
    license_status  TEXT        NOT NULL CHECK (license_status IN (
        'public_domain', 'government_open', 'owned', 'licensed', 'reference_only', 'restricted', 'unclear')),
    review_status   TEXT        NOT NULL CHECK (review_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived')),
    version         INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    reviewed_by     TEXT        NOT NULL CHECK (length(reviewed_by) BETWEEN 1 AND 128),
    reviewed_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason          TEXT        NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
    CHECK (review_status <> 'approved' OR source_type NOT IN ('ai_generated_practice', 'unverified_research_lead')),
    CHECK (review_status <> 'approved' OR license_status IN ('public_domain', 'government_open', 'owned', 'licensed'))
);
CREATE INDEX IF NOT EXISTS exam_review_decisions_exam_idx ON public.exam_review_decisions (exam_slug, review_status);

ALTER TABLE public.exam_review_decisions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.exam_review_decisions FROM PUBLIC;

-- ------------------------------------------------------------------ exam_review_events (append-only)
CREATE TABLE IF NOT EXISTS public.exam_review_events (
    id            BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fingerprint   TEXT        NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{16,64}$'),
    content_hash  TEXT        NOT NULL CHECK (content_hash ~ '^eh1:[0-9a-f]{64}$'),
    from_status   TEXT        NOT NULL,
    to_status     TEXT        NOT NULL CHECK (to_status IN (
        'research', 'pending_review', 'approved', 'rejected', 'needs_correction', 'archived')),
    reviewer_id   TEXT        NOT NULL CHECK (length(reviewer_id) BETWEEN 1 AND 128),
    reason        TEXT        NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
    decided_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS exam_review_events_fp_idx ON public.exam_review_events (fingerprint, id DESC);

CREATE OR REPLACE FUNCTION public.exam_review_events_append_only()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
BEGIN
    RAISE EXCEPTION 'exam_review_events is append-only (% refused)', TG_OP USING ERRCODE = '42501';
END
$$;

DROP TRIGGER IF EXISTS exam_review_events_no_update ON public.exam_review_events;
CREATE TRIGGER exam_review_events_no_update
    BEFORE UPDATE OR DELETE ON public.exam_review_events
    FOR EACH ROW EXECUTE FUNCTION public.exam_review_events_append_only();
DROP TRIGGER IF EXISTS exam_review_events_no_truncate ON public.exam_review_events;
CREATE TRIGGER exam_review_events_no_truncate
    BEFORE TRUNCATE ON public.exam_review_events
    FOR EACH STATEMENT EXECUTE FUNCTION public.exam_review_events_append_only();

ALTER TABLE public.exam_review_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.exam_review_events FROM PUBLIC;
REVOKE ALL ON FUNCTION public.exam_review_events_append_only() FROM PUBLIC;

-- ------------------------------------------------------------------ privileges (service_role only)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE public.admin_role_assignments, public.exam_review_decisions,
                            public.exam_review_events FROM anon;
        REVOKE ALL ON FUNCTION public.exam_review_events_append_only() FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE public.admin_role_assignments, public.exam_review_decisions,
                            public.exam_review_events FROM authenticated;
        REVOKE ALL ON FUNCTION public.exam_review_events_append_only() FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        REVOKE ALL ON TABLE public.admin_role_assignments, public.exam_review_decisions,
                            public.exam_review_events FROM service_role;
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.admin_role_assignments TO service_role;
        GRANT SELECT, INSERT, UPDATE ON TABLE public.exam_review_decisions TO service_role;
        GRANT SELECT, INSERT ON TABLE public.exam_review_events TO service_role;
    END IF;
END
$$;

COMMENT ON TABLE public.admin_role_assignments IS
    'Admin 2.0 in-app role assignments (migration 047). Never super_admin; read only when ADMIN_IN_APP_ROLES=true.';
COMMENT ON TABLE public.exam_review_decisions IS
    'Admin 2.0 persisted exam review: current decision per dataset item, bound to its content hash (migration 047).';
COMMENT ON TABLE public.exam_review_events IS
    'Admin 2.0 exam review history (migration 047). UPDATE/DELETE/TRUNCATE refused by trigger.';
