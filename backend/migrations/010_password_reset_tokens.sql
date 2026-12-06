-- 010. password_reset_tokens
--   Single-use password reset links for email accounts (backend/password_reset.py).
--   Only SHA-256(token) is stored; the token itself exists only in the email.
--   Additive and idempotent: one new table, no change to existing tables or data.
--
--   Run once in the Supabase SQL Editor (same project the API uses) BEFORE
--   deploying the API version that serves /api/auth/password-reset/*.
--
--   Purge (optional, e.g. daily with pg_cron):
--     DELETE FROM public.password_reset_tokens WHERE expires_at < now() - interval '1 day';

CREATE TABLE IF NOT EXISTS public.password_reset_tokens (
    id          BIGSERIAL   PRIMARY KEY,
    token_hash  TEXT        NOT NULL UNIQUE,
    user_id     TEXT        NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ
);

COMMENT ON TABLE  public.password_reset_tokens IS 'Single-use password reset tokens. token_hash = sha256 hex of the emailed token. used_at set when consumed or superseded.';
COMMENT ON COLUMN public.password_reset_tokens.token_hash IS 'SHA-256 hex digest of the token. The token itself is never stored.';

CREATE INDEX IF NOT EXISTS password_reset_tokens_user_idx
    ON public.password_reset_tokens (user_id);
CREATE INDEX IF NOT EXISTS password_reset_tokens_expires_idx
    ON public.password_reset_tokens (expires_at);

-- The API uses the service_role key (bypasses RLS). No client may read or write.
ALTER TABLE public.password_reset_tokens ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.password_reset_tokens FROM anon, authenticated;
