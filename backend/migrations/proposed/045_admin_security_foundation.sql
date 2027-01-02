-- ============================================================
-- MIGRATION 045 (PROPOSED): Admin 2.0 security foundation
-- Project  : Vocabist -> Supabase (STAGING/PROD ONLY WITH OWNER APPROVAL)
-- Blueprint: docs/ADMIN_2_0_AUDIT_AND_BLUEPRINT.md, SC-01 and SC-03
--
-- Creates:
--   1. public.admin_action_log: append-only history of administrative actions (SC-01).
--      * RLS on, no client policies; service_role may only SELECT and INSERT.
--      * A trigger refuses UPDATE, DELETE and TRUNCATE for every role, including the table owner,
--        so a row cannot be changed or removed through the API or the service-role key.
--      * content_hash is the SHA-256 the API computed over the row's content fields
--        (admin_store.content_hash); recomputing it detects a changed row.
--   2. public.admin_step_up_grants: one short-lived re-authentication grant per session (SC-03).
--      * ON DELETE CASCADE from user_sessions: signing out, revoking or expiring-and-purging a
--        session removes its grant. ON UPDATE CASCADE covers the legacy raw-to-hash token upgrade.
--      * ON DELETE CASCADE from users.
--      * RLS on, no client policies; service_role only.
--   3. public.admin_audit_unified: a read view over admin_action_log and the existing audit tables
--      that exist in this database (content_audit_log 018, entitlement_audit_log 016, and, only
--      if present, ai_settings_audit 029 and social_moderation_audit 041). Missing tables are
--      skipped, so the view never claims history that was not recorded.
--
-- Safety   : Additive. Changes no existing table, row, function or privilege. Does not touch
--            users.xp, users.tier, FSRS columns, entitlements, AI settings or any content.
-- Depends  : 003 (users, user_sessions), 016 (entitlement_audit_log), 018 (content_audit_log)
-- Rollback : backend/migrations/proposed/045_admin_security_foundation_rollback.sql
-- Verify   : backend/migrations/verify/045_functional_check.sql
-- ============================================================

DO $$
BEGIN
    IF to_regclass('public.users') IS NULL OR to_regclass('public.user_sessions') IS NULL THEN
        RAISE EXCEPTION 'migration 045: public.users / public.user_sessions missing (apply 003 first)'
            USING ERRCODE = '55000';
    END IF;
    IF to_regclass('public.content_audit_log') IS NULL OR to_regclass('public.entitlement_audit_log') IS NULL THEN
        RAISE EXCEPTION 'migration 045: content_audit_log (018) / entitlement_audit_log (016) missing'
            USING ERRCODE = '55000';
    END IF;
END
$$;

-- ------------------------------------------------------------------ admin_action_log
CREATE TABLE IF NOT EXISTS public.admin_action_log (
    id                BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_user_id     TEXT        NOT NULL CHECK (length(actor_user_id) BETWEEN 1 AND 128),
    actor_roles       TEXT[]      NOT NULL DEFAULT '{}' CHECK (cardinality(actor_roles) <= 16),
    action            TEXT        NOT NULL CHECK (action ~ '^[a-z][a-z0-9_.]{2,59}$'),
    subject_type      TEXT        NOT NULL CHECK (length(subject_type) BETWEEN 1 AND 40),
    subject_id        TEXT        CHECK (subject_id IS NULL OR length(subject_id) <= 200),
    result            TEXT        NOT NULL CHECK (result IN ('requested', 'succeeded', 'refused', 'failed', 'observed')),
    reason            TEXT        CHECK (reason IS NULL OR length(reason) <= 500),
    source            TEXT        NOT NULL CHECK (source IN ('api', 'environment', 'system')),
    before            JSONB       CHECK (before IS NULL OR octet_length(before::text) <= 16384),
    after             JSONB       CHECK (after IS NULL OR octet_length(after::text) <= 16384),
    details           JSONB       NOT NULL DEFAULT '{}'::jsonb CHECK (octet_length(details::text) <= 16384),
    request_id        TEXT        CHECK (request_id IS NULL OR length(request_id) <= 64),
    role_map_version  TEXT        CHECK (role_map_version IS NULL OR length(role_map_version) <= 64),
    content_hash      TEXT        NOT NULL CHECK (content_hash ~ '^ah1:[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS admin_action_log_at_idx      ON public.admin_action_log (at DESC);
CREATE INDEX IF NOT EXISTS admin_action_log_actor_idx   ON public.admin_action_log (actor_user_id, id DESC);
CREATE INDEX IF NOT EXISTS admin_action_log_subject_idx ON public.admin_action_log (subject_type, subject_id, id DESC);
CREATE INDEX IF NOT EXISTS admin_action_log_action_idx  ON public.admin_action_log (action, id DESC);

CREATE OR REPLACE FUNCTION public.admin_action_log_append_only()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog
AS $$
BEGIN
    RAISE EXCEPTION 'admin_action_log is append-only (% refused)', TG_OP USING ERRCODE = '42501';
END
$$;

DROP TRIGGER IF EXISTS admin_action_log_no_update ON public.admin_action_log;
CREATE TRIGGER admin_action_log_no_update
    BEFORE UPDATE OR DELETE ON public.admin_action_log
    FOR EACH ROW EXECUTE FUNCTION public.admin_action_log_append_only();
DROP TRIGGER IF EXISTS admin_action_log_no_truncate ON public.admin_action_log;
CREATE TRIGGER admin_action_log_no_truncate
    BEFORE TRUNCATE ON public.admin_action_log
    FOR EACH STATEMENT EXECUTE FUNCTION public.admin_action_log_append_only();

ALTER TABLE public.admin_action_log ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.admin_action_log FROM PUBLIC;
REVOKE ALL ON FUNCTION public.admin_action_log_append_only() FROM PUBLIC;

-- ------------------------------------------------------------------ admin_step_up_grants
CREATE TABLE IF NOT EXISTS public.admin_step_up_grants (
    session_token     TEXT        PRIMARY KEY
                                  REFERENCES public.user_sessions (session_token) ON DELETE CASCADE ON UPDATE CASCADE,
    user_id           TEXT        NOT NULL REFERENCES public.users (user_id) ON DELETE CASCADE,
    method            TEXT        NOT NULL CHECK (method IN ('password', 'google')),
    role_map_version  TEXT        NOT NULL CHECK (length(role_map_version) BETWEEN 1 AND 64),
    granted_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at        TIMESTAMPTZ NOT NULL,
    CHECK (expires_at > granted_at AND expires_at <= granted_at + interval '10 minutes 5 seconds')
);
CREATE INDEX IF NOT EXISTS admin_step_up_grants_user_idx ON public.admin_step_up_grants (user_id);

ALTER TABLE public.admin_step_up_grants ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.admin_step_up_grants FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE public.admin_action_log, public.admin_step_up_grants FROM anon;
        REVOKE ALL ON FUNCTION public.admin_action_log_append_only() FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE public.admin_action_log, public.admin_step_up_grants FROM authenticated;
        REVOKE ALL ON FUNCTION public.admin_action_log_append_only() FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        REVOKE ALL ON TABLE public.admin_action_log FROM service_role;
        GRANT SELECT, INSERT ON TABLE public.admin_action_log TO service_role;
        REVOKE ALL ON TABLE public.admin_step_up_grants FROM service_role;
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.admin_step_up_grants TO service_role;
    END IF;
END
$$;

-- ------------------------------------------------------------------ admin_audit_unified (read view)
-- Built dynamically: only audit tables that exist in this database are included.
DO $$
DECLARE
    v_sql text;
BEGIN
    v_sql := $q$
        SELECT 'admin'::text AS source, id::text AS source_id, at, actor_user_id AS actor, action,
               subject_type, subject_id, result, reason, details
          FROM public.admin_action_log
        UNION ALL
        SELECT 'content', id::text, created_at, actor, action, 'content', word_id,
               'succeeded', reason,
               jsonb_build_object('from_status', from_status, 'to_status', to_status) || details
          FROM public.content_audit_log
        UNION ALL
        SELECT 'billing', id::text, created_at, actor, action, 'user', user_id, 'succeeded', reason, details
          FROM public.entitlement_audit_log
    $q$;
    IF to_regclass('public.ai_settings_audit') IS NOT NULL THEN
        v_sql := v_sql || $q$
        UNION ALL
        SELECT 'ai', id::text, changed_at, actor, 'ai.settings.' || action, 'setting', key, 'succeeded', reason,
               jsonb_build_object('old_version', old_version, 'new_version', new_version)
          FROM public.ai_settings_audit
        $q$;
    END IF;
    IF to_regclass('public.social_moderation_audit') IS NOT NULL THEN
        v_sql := v_sql || $q$
        UNION ALL
        SELECT 'moderation', id::text, created_at, moderator_id, 'moderation.' || action, target_type, target_id,
               'succeeded', note, jsonb_build_object('report_id', report_id)
          FROM public.social_moderation_audit
        $q$;
    END IF;
    EXECUTE 'CREATE OR REPLACE VIEW public.admin_audit_unified WITH (security_invoker = true) AS ' || v_sql;
END
$$;

REVOKE ALL ON public.admin_audit_unified FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON public.admin_audit_unified FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON public.admin_audit_unified FROM authenticated;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        GRANT SELECT ON public.admin_audit_unified TO service_role;
    END IF;
END
$$;

COMMENT ON TABLE public.admin_action_log IS
    'Admin 2.0 append-only action history (migration 045). UPDATE/DELETE/TRUNCATE refused by trigger.';
COMMENT ON TABLE public.admin_step_up_grants IS
    'Admin 2.0 step-up grants: one per session, at most 10 minutes (migration 045).';
