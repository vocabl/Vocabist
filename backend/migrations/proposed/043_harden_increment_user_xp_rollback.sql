-- ============================================================
-- ROLLBACK / RECOVERY PROCEDURE for Migration 043
-- ============================================================
-- IMPORTANT:
--   Because the pre-043 production definition of public.increment_user_xp
--   had NO search_path pin, NO upper-bound validation, and granted EXECUTE
--   to PUBLIC / anon / authenticated, this rollback script intentionally does
--   NOT re-grant EXECUTE to PUBLIC, anon, or authenticated.
--
--   To revert to the exact pre-043 function body ONLY in an emergency
--   (e.g. an unexpected compatibility issue in staging), restore the function
--   definition from the pre-migration pg_dump / owner backup snapshot, then
--   keep EXECUTE revoked from PUBLIC, anon, and authenticated unless an owner
--   security exception explicitly directs otherwise.
--
--   This file safely ensures hardened privileges remain enforced if run.
-- ============================================================

DO $$
BEGIN
    IF to_regprocedure('public.increment_user_xp(text,integer)') IS NOT NULL THEN
        REVOKE ALL ON FUNCTION public.increment_user_xp(text, integer) FROM PUBLIC;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
            REVOKE ALL ON FUNCTION public.increment_user_xp(text, integer) FROM anon;
        END IF;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
            REVOKE ALL ON FUNCTION public.increment_user_xp(text, integer) FROM authenticated;
        END IF;
    END IF;
END
$$;
