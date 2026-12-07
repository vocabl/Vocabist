-- ============================================================
-- MIGRATION 020: Store session tokens as SHA-256 hashes only
-- Project  : Vocabist -> Supabase
-- Purpose  : user_sessions.session_token held the raw bearer token. The API release
--            with backend/session_tokens.py stores "h1:" || hex(sha256(token)) for new
--            sessions and upgrades an old raw row the first time it is used. This
--            migration upgrades every remaining raw row at once, so no usable token is
--            left at rest. Students stay signed in: the app keeps its raw token and the
--            API hashes it on every request.
-- !! ORDER : Run ONLY AFTER the API release that understands hashed tokens is live
--            (GET /api/auth/me works for an existing session). An older API looks up the
--            raw token and would sign out everyone whose row was hashed. For the same
--            reason, after this migration the API must not be rolled back to a release
--            before session hashing (docs/SESSION_TOKEN_SECURITY.md).
-- Safety   : Changes only rows that are not hashed yet (idempotent). One UPDATE; rows
--            locked by a concurrent lazy upgrade are simply waited for. The unique index
--            on session_token is kept (lookups stay index scans). The hash is the same
--            as session_tokens.hash_token (UTF-8 bytes, lowercase hex).
-- Depends  : 003 (user_sessions), 019 (RLS on user_sessions; recommended, not required)
-- Rollback : not reversible (hashes cannot be turned back into tokens); roll forward.
-- ============================================================

UPDATE public.user_sessions
SET session_token = 'h1:' || encode(sha256(convert_to(session_token, 'UTF8')), 'hex')
WHERE session_token NOT LIKE 'h1:%';

COMMENT ON COLUMN public.user_sessions.session_token IS
    'h1:<hex SHA-256 of the bearer token> (backend/session_tokens.py). The token itself is never stored. Rows without the prefix are pre-020 raw tokens, upgraded on first use.';
