-- ============================================================
-- ROLLBACK of proposed migration 028 (word key repair backups)
-- Refuses while any repair is applied and not reverted (its backup rows are the only way
-- to undo it): revert first with `tools/word_key_repair.py rollback`. Otherwise drops the
-- backup table. Idempotent.
-- ============================================================
DO $$
BEGIN
    IF to_regclass('public.word_key_repairs') IS NULL THEN
        RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM public.word_key_repairs WHERE reverted_at IS NULL) THEN
        RAISE EXCEPTION 'VOCABIST_REPAIRS_NOT_REVERTED: revert the applied word key repairs first';
    END IF;
    DROP TABLE public.word_key_repairs;
END
$$;
