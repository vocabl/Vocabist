-- ============================================================
-- MIGRATION 016: Entitlement security (Pro access is decided by the server)
-- Project  : Vocabist -> Supabase
-- Purpose  : Pro can no longer be granted by a client request. It comes only from
--              * a payment provider, verified server-to-server (RevenueCat), or
--              * an administrator grant (reason, duration and actor recorded).
--            Every change is written to an audit log; provider events are
--            de-duplicated by event id.
-- Safety   : Additive: two tables, one audit table, one nullable column, four
--            functions. Existing users and subscriptions are not changed:
--            users.tier = 'pro' with pro_until NULL stays Pro ("legacy" access, from
--            the former preview activation) until an administrator revokes it.
--            Safe to run more than once.
-- Depends  : 003 (users, subscriptions)
-- Run via  : Supabase Dashboard -> SQL Editor, BEFORE deploying the API release that
--            calls these functions (docs/SUBSCRIPTIONS.md).
-- Rollback : roll the API back first; the tables can then stay unused. Do not drop
--            them while that release runs (they hold the audit trail).
-- ============================================================

-- When grant-based Pro ends. NULL with tier 'pro' = legacy access (no expiry known).
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS pro_until TIMESTAMPTZ;

COMMENT ON COLUMN public.users.pro_until IS
    'Pro access from entitlement_grants ends at this time (maintained by refresh_user_entitlement). NULL with tier=pro: legacy access.';

CREATE TABLE IF NOT EXISTS public.entitlement_grants (
    id                BIGSERIAL   PRIMARY KEY,
    user_id           TEXT        NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    plan              TEXT        NOT NULL DEFAULT 'pro' CHECK (plan = 'pro'),
    source            TEXT        NOT NULL CHECK (source IN ('admin', 'provider')),
    provider          TEXT        CHECK (provider IS NULL OR length(provider) <= 40),
    starts_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at        TIMESTAMPTZ NOT NULL,
    granted_by        TEXT        NOT NULL CHECK (length(granted_by) <= 200),   -- admin user id or provider name
    reason            TEXT        CHECK (reason IS NULL OR length(reason) <= 500),
    reference         TEXT        CHECK (reference IS NULL OR length(reference) <= 200), -- provider product / store reference
    revoked_at        TIMESTAMPTZ,
    revoked_by        TEXT        CHECK (revoked_by IS NULL OR length(revoked_by) <= 200),
    revoke_reason     TEXT        CHECK (revoke_reason IS NULL OR length(revoke_reason) <= 500),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (expires_at > starts_at),
    CHECK (source <> 'admin' OR (reason IS NOT NULL AND length(reason) >= 3)),
    CHECK (source <> 'provider' OR provider IS NOT NULL)
);

-- One live provider grant per student and provider (updated on every verified sync).
CREATE UNIQUE INDEX IF NOT EXISTS entitlement_grants_provider_live
    ON public.entitlement_grants (user_id, provider)
    WHERE source = 'provider' AND revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS entitlement_grants_user_idx
    ON public.entitlement_grants (user_id, expires_at DESC);

-- Provider webhook deliveries already handled (replays and retries are no-ops).
CREATE TABLE IF NOT EXISTS public.billing_events (
    provider     TEXT        NOT NULL CHECK (length(provider) <= 40),
    event_id     TEXT        NOT NULL CHECK (length(event_id) <= 200),
    user_id      TEXT,
    event_type   TEXT        CHECK (event_type IS NULL OR length(event_type) <= 60),
    outcome      TEXT        NOT NULL CHECK (length(outcome) <= 60),
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, event_id)
);

-- Append-only audit trail of every entitlement change and refusal that matters.
CREATE TABLE IF NOT EXISTS public.entitlement_audit_log (
    id          BIGSERIAL   PRIMARY KEY,
    user_id     TEXT        NOT NULL,
    action      TEXT        NOT NULL CHECK (action IN ('admin_grant', 'admin_revoke', 'provider_sync',
                                                         'provider_revoke', 'expired', 'legacy_revoke')),
    actor       TEXT        NOT NULL CHECK (length(actor) <= 200),
    reason      TEXT        CHECK (reason IS NULL OR length(reason) <= 500),
    details     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS entitlement_audit_user_idx
    ON public.entitlement_audit_log (user_id, created_at DESC);

ALTER TABLE public.entitlement_grants     ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.billing_events         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.entitlement_audit_log  ENABLE ROW LEVEL SECURITY;

-- ------------------------------------------------------------
-- refresh_user_entitlement: recompute users.tier / pro_until from live grants.
-- Caller must hold the users row lock. Legacy Pro (tier pro, pro_until NULL, no live
-- grant) is left as it is.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.refresh_user_entitlement(p_user_id TEXT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_until  TIMESTAMPTZ;
    v_tier   TEXT;
    v_prev   TIMESTAMPTZ;
BEGIN
    -- clock_timestamp(), not now(): now() is the start of this transaction, which may
    -- have waited for the users row lock while another transaction inserted a grant
    -- (its starts_at would then be "in the future" and the grant ignored).
    SELECT max(expires_at) INTO v_until
    FROM public.entitlement_grants
    WHERE user_id = p_user_id AND revoked_at IS NULL
      AND starts_at <= clock_timestamp() AND expires_at > clock_timestamp();
    SELECT tier, pro_until INTO v_tier, v_prev FROM public.users WHERE user_id = p_user_id;
    IF v_until IS NOT NULL THEN
        UPDATE public.users SET tier = 'pro', pro_until = v_until WHERE user_id = p_user_id;
        v_tier := 'pro';
    ELSIF v_prev IS NOT NULL THEN
        -- grant-based access ended (expired or revoked)
        UPDATE public.users SET tier = 'free', pro_until = NULL WHERE user_id = p_user_id;
        v_tier := 'free';
    END IF;
    RETURN jsonb_build_object('tier', v_tier, 'pro_until', v_until,
                              'legacy', v_until IS NULL AND v_tier = 'pro');
END;
$$;

-- ------------------------------------------------------------
-- admin_grant_entitlement: Pro for p_days, by an administrator (checked by the API),
-- with a reason. One transaction: lock, grant, recompute, audit.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.admin_grant_entitlement(
    p_user_id  TEXT,
    p_admin_id TEXT,
    p_days     INTEGER,
    p_reason   TEXT
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_user  TEXT;
    v_id    BIGINT;
    r       JSONB;
BEGIN
    IF p_admin_id IS NULL OR p_admin_id = '' THEN
        RAISE EXCEPTION 'admin_grant_entitlement: admin is required' USING ERRCODE = '22023';
    END IF;
    IF p_days IS NULL OR p_days < 1 OR p_days > 366 THEN
        RAISE EXCEPTION 'admin_grant_entitlement: days must be 1-366' USING ERRCODE = '22023';
    END IF;
    IF p_reason IS NULL OR length(trim(p_reason)) < 3 OR length(p_reason) > 500 THEN
        RAISE EXCEPTION 'admin_grant_entitlement: a reason is required' USING ERRCODE = '22023';
    END IF;
    SELECT user_id INTO v_user FROM public.users WHERE user_id = p_user_id FOR UPDATE;
    IF v_user IS NULL THEN
        RETURN jsonb_build_object('status', 'no_user');
    END IF;
    INSERT INTO public.entitlement_grants (user_id, source, expires_at, granted_by, reason)
    VALUES (p_user_id, 'admin', now() + make_interval(days => p_days), p_admin_id, trim(p_reason))
    RETURNING id INTO v_id;
    r := public.refresh_user_entitlement(p_user_id);
    INSERT INTO public.entitlement_audit_log (user_id, action, actor, reason, details)
    VALUES (p_user_id, 'admin_grant', p_admin_id, trim(p_reason),
            jsonb_build_object('grant_id', v_id, 'days', p_days));
    RETURN jsonb_build_object('status', 'granted', 'grant_id', v_id) || r;
END;
$$;

-- ------------------------------------------------------------
-- admin_revoke_entitlement: end every live grant (and legacy access) now.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.admin_revoke_entitlement(
    p_user_id  TEXT,
    p_admin_id TEXT,
    p_reason   TEXT
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_user   TEXT;
    v_tier   TEXT;
    v_until  TIMESTAMPTZ;
    v_count  INTEGER;
    r        JSONB;
BEGIN
    IF p_admin_id IS NULL OR p_admin_id = '' OR p_reason IS NULL OR length(trim(p_reason)) < 3 THEN
        RAISE EXCEPTION 'admin_revoke_entitlement: admin and reason are required' USING ERRCODE = '22023';
    END IF;
    SELECT user_id, tier, pro_until INTO v_user, v_tier, v_until
    FROM public.users WHERE user_id = p_user_id FOR UPDATE;
    IF v_user IS NULL THEN
        RETURN jsonb_build_object('status', 'no_user');
    END IF;
    UPDATE public.entitlement_grants
    SET revoked_at = now(), revoked_by = p_admin_id, revoke_reason = trim(p_reason), updated_at = now()
    WHERE user_id = p_user_id AND revoked_at IS NULL AND expires_at > now();
    GET DIAGNOSTICS v_count = ROW_COUNT;
    IF v_tier = 'pro' AND v_until IS NULL THEN
        UPDATE public.users SET tier = 'free' WHERE user_id = p_user_id;     -- legacy access
        UPDATE public.subscriptions SET status = 'cancelled', cancelled_at = now()
        WHERE user_id = p_user_id AND status = 'active';
        INSERT INTO public.entitlement_audit_log (user_id, action, actor, reason)
        VALUES (p_user_id, 'legacy_revoke', p_admin_id, trim(p_reason));
    END IF;
    r := public.refresh_user_entitlement(p_user_id);
    INSERT INTO public.entitlement_audit_log (user_id, action, actor, reason, details)
    VALUES (p_user_id, 'admin_revoke', p_admin_id, trim(p_reason), jsonb_build_object('grants_revoked', v_count));
    RETURN jsonb_build_object('status', 'revoked', 'grants_revoked', v_count) || r;
END;
$$;

-- ------------------------------------------------------------
-- apply_provider_entitlement: the result of a server-to-server provider check.
--   p_event_id (optional): webhook delivery id; a repeat returns 'duplicate'.
--   p_active/p_expires_at: what the PROVIDER's API reported for this student.
-- ------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.apply_provider_entitlement(
    p_user_id     TEXT,
    p_provider    TEXT,
    p_event_id    TEXT,
    p_event_type  TEXT,
    p_active      BOOLEAN,
    p_expires_at  TIMESTAMPTZ,
    p_reference   TEXT
) RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
SET lock_timeout = '5s'
AS $$
DECLARE
    v_user     TEXT;
    v_inserted INTEGER;
    v_grant    BIGINT;
    r          JSONB;
BEGIN
    IF p_provider IS NULL OR p_provider !~ '^[a-z0-9_]{2,40}$' THEN
        RAISE EXCEPTION 'apply_provider_entitlement: invalid provider' USING ERRCODE = '22023';
    END IF;
    IF p_active AND (p_expires_at IS NULL OR p_expires_at <= now()) THEN
        RAISE EXCEPTION 'apply_provider_entitlement: an active entitlement needs a future expiry'
            USING ERRCODE = '22023';
    END IF;
    IF p_event_id IS NOT NULL THEN
        INSERT INTO public.billing_events (provider, event_id, user_id, event_type, outcome)
        VALUES (p_provider, left(p_event_id, 200), p_user_id, left(p_event_type, 60), 'received')
        ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_inserted = ROW_COUNT;
        IF v_inserted = 0 THEN
            RETURN jsonb_build_object('status', 'duplicate');
        END IF;
    END IF;
    SELECT user_id INTO v_user FROM public.users WHERE user_id = p_user_id FOR UPDATE;
    IF v_user IS NULL THEN
        IF p_event_id IS NOT NULL THEN
            UPDATE public.billing_events SET outcome = 'unknown_user'
            WHERE provider = p_provider AND event_id = left(p_event_id, 200);
        END IF;
        RETURN jsonb_build_object('status', 'no_user');
    END IF;

    IF p_active THEN
        UPDATE public.entitlement_grants
        SET expires_at = p_expires_at, reference = left(p_reference, 200), updated_at = now()
        WHERE user_id = p_user_id AND source = 'provider' AND provider = p_provider AND revoked_at IS NULL
        RETURNING id INTO v_grant;
        IF v_grant IS NULL THEN
            INSERT INTO public.entitlement_grants (user_id, source, provider, expires_at, granted_by, reference)
            VALUES (p_user_id, 'provider', p_provider, p_expires_at, p_provider, left(p_reference, 200))
            RETURNING id INTO v_grant;
        END IF;
        INSERT INTO public.entitlement_audit_log (user_id, action, actor, details)
        VALUES (p_user_id, 'provider_sync', p_provider,
                jsonb_build_object('grant_id', v_grant, 'expires_at', p_expires_at, 'event_type', p_event_type));
    ELSE
        UPDATE public.entitlement_grants
        SET revoked_at = now(), revoked_by = p_provider, revoke_reason = 'not active at provider', updated_at = now()
        WHERE user_id = p_user_id AND source = 'provider' AND provider = p_provider AND revoked_at IS NULL
        RETURNING id INTO v_grant;
        IF v_grant IS NOT NULL THEN
            INSERT INTO public.entitlement_audit_log (user_id, action, actor, details)
            VALUES (p_user_id, 'provider_revoke', p_provider,
                    jsonb_build_object('grant_id', v_grant, 'event_type', p_event_type));
        END IF;
    END IF;
    r := public.refresh_user_entitlement(p_user_id);
    IF p_event_id IS NOT NULL THEN
        UPDATE public.billing_events SET outcome = CASE WHEN p_active THEN 'active' ELSE 'inactive' END
        WHERE provider = p_provider AND event_id = left(p_event_id, 200);
    END IF;
    RETURN jsonb_build_object('status', CASE WHEN p_active THEN 'active' ELSE 'inactive' END,
                              'grant_id', v_grant) || r;
END;
$$;

-- Only the API (service_role) may call these.
DO $$
DECLARE
    f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'public.refresh_user_entitlement(TEXT)',
        'public.admin_grant_entitlement(TEXT, TEXT, INTEGER, TEXT)',
        'public.admin_revoke_entitlement(TEXT, TEXT, TEXT)',
        'public.apply_provider_entitlement(TEXT, TEXT, TEXT, TEXT, BOOLEAN, TIMESTAMPTZ, TEXT)']
    LOOP
        EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM PUBLIC';
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM anon';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            EXECUTE 'REVOKE EXECUTE ON FUNCTION ' || f || ' FROM authenticated';
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE 'GRANT EXECUTE ON FUNCTION ' || f || ' TO service_role';
        END IF;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'GRANT ALL ON public.entitlement_grants, public.billing_events, public.entitlement_audit_log TO service_role';
        EXECUTE 'GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO service_role';
    END IF;
END
$$;

-- Verification (read-only):
--   SELECT count(*) FROM users WHERE tier = 'pro' AND pro_until IS NULL;   -- legacy Pro (preview activations)
--   SELECT user_id, action, actor, reason, created_at FROM entitlement_audit_log ORDER BY id DESC LIMIT 20;
