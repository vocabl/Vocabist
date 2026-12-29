-- ============================================================
-- ROLLBACK / RECOVERY PROCEDURE for Migration 044
-- ============================================================
-- IMPORTANT:
--   public.xp_award_ledger is INTENTIONALLY RETAINED on rollback.
--   Dropping the ledger while awarded XP remains in public.users.xp /
--   public.profiles.xp would erase duplicate-award evidence and allow
--   previously awarded attempt_ids to be replayed for a second award.
--
--   This script only removes the RPC wrapper if an emergency RPC rollback
--   is required, while preserving all historical idempotency records.
--   Only drop public.xp_award_ledger manually if restoring the entire
--   database to a pre-044 pg_dump snapshot.
-- ============================================================

DROP FUNCTION IF EXISTS public.award_xp_idempotent(text, text, integer);
DROP FUNCTION IF EXISTS public.purge_expired_xp_award_ledger(integer);
