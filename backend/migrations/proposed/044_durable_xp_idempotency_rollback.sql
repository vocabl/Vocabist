-- ============================================================
-- ROLLBACK for Migration 044 (Durable XP Award Idempotency)
-- Removes award_xp_idempotent, purge_expired_xp_award_ledger,
-- and xp_award_ledger. Does NOT touch Migration 043 or users/profiles.
-- ============================================================

DROP FUNCTION IF EXISTS public.award_xp_idempotent(text, text, integer);
DROP FUNCTION IF EXISTS public.purge_expired_xp_award_ledger(integer);
DROP TABLE IF EXISTS public.xp_award_ledger;
