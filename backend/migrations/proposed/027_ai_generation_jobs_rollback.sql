-- ============================================================
-- ROLLBACK of proposed migration 027 (durable AI generation jobs)
-- Removes the six ai_job_* functions, so the API falls back to the file job store, and
-- KEEPS every job row: the table is renamed to ai_generation_jobs_rolled_back_027 (RLS
-- stays on, no client role can read it). Refuses to run if that name is already taken,
-- so a second rollback can never overwrite the first one's rows.
-- To restore after re-applying 027:
--   INSERT INTO public.ai_generation_jobs SELECT * FROM public.ai_generation_jobs_rolled_back_027
--   ON CONFLICT (id) DO NOTHING;
-- Run via the Supabase SQL editor in one transaction. Idempotent: nothing to do -> no-op.
-- ============================================================

DROP FUNCTION IF EXISTS public.ai_job_create(jsonb);
DROP FUNCTION IF EXISTS public.ai_job_cas(text, bigint, jsonb);
DROP FUNCTION IF EXISTS public.ai_job_get(text);
DROP FUNCTION IF EXISTS public.ai_job_status(text);
DROP FUNCTION IF EXISTS public.ai_job_list(integer, boolean);
DROP FUNCTION IF EXISTS public.ai_job_import(jsonb);

DO $$
BEGIN
    IF to_regclass('public.ai_generation_jobs') IS NULL THEN
        RETURN;                                                  -- already rolled back / never applied
    END IF;
    IF to_regclass('public.ai_generation_jobs_rolled_back_027') IS NOT NULL THEN
        RAISE EXCEPTION 'VOCABIST_ROLLBACK_TARGET_EXISTS: public.ai_generation_jobs_rolled_back_027 already exists';
    END IF;
    ALTER TABLE public.ai_generation_jobs RENAME TO ai_generation_jobs_rolled_back_027;
    -- free the index names so a re-applied 027 can create its own
    ALTER INDEX IF EXISTS public.ai_generation_jobs_one_active_per_settings RENAME TO ai_generation_jobs_rb027_one_active;
    ALTER INDEX IF EXISTS public.ai_generation_jobs_idempotency RENAME TO ai_generation_jobs_rb027_idempotency;
    ALTER INDEX IF EXISTS public.ai_generation_jobs_created_at RENAME TO ai_generation_jobs_rb027_created_at;
    ALTER INDEX IF EXISTS public.ai_generation_jobs_active_lease RENAME TO ai_generation_jobs_rb027_active_lease;
    ALTER INDEX IF EXISTS public.ai_generation_jobs_pkey RENAME TO ai_generation_jobs_rb027_pkey;
    ALTER TABLE public.ai_generation_jobs_rolled_back_027
        RENAME CONSTRAINT ai_generation_jobs_no_overshoot TO ai_generation_jobs_rb027_no_overshoot;
    ALTER TABLE public.ai_generation_jobs_rolled_back_027
        RENAME CONSTRAINT ai_generation_jobs_running_has_worker TO ai_generation_jobs_rb027_running_has_worker;
END
$$;
