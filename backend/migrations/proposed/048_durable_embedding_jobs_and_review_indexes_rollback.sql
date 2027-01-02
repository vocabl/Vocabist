-- =============================================================================
-- Vocabist Migration 048 ROLLBACK (PROPOSED)
-- Drops only the additive RPC functions, indexes, and nullable/defaulted
-- columns added by 048_durable_embedding_jobs_and_review_indexes.sql.
-- Preserves all existing public.embedding_jobs and public.words rows.
-- =============================================================================

DROP INDEX IF EXISTS public.words_quality_codes_gin_idx;
DROP INDEX IF EXISTS public.words_status_collection_created_id_idx;
DROP INDEX IF EXISTS public.words_status_entry_type_created_id_idx;
DROP INDEX IF EXISTS public.words_status_created_id_idx;
ALTER TABLE public.words DROP COLUMN IF EXISTS quality_codes;

DROP FUNCTION IF EXISTS public.embedding_job_recover_expired(TIMESTAMPTZ);
DROP FUNCTION IF EXISTS public.embedding_job_finish(TEXT, TEXT, BIGINT, TEXT, JSONB, TIMESTAMPTZ);
DROP FUNCTION IF EXISTS public.embedding_job_heartbeat(TEXT, TEXT, BIGINT, INTEGER, JSONB, TIMESTAMPTZ);
DROP FUNCTION IF EXISTS public.embedding_job_claim(TEXT, INTEGER, TIMESTAMPTZ, TEXT);
DROP FUNCTION IF EXISTS public.embedding_job_create(JSONB);

DROP INDEX IF EXISTS public.embedding_jobs_lease_expiry;
DROP INDEX IF EXISTS public.embedding_jobs_claimable;
DROP INDEX IF EXISTS public.embedding_jobs_idempotency;

ALTER TABLE public.embedding_jobs
    DROP CONSTRAINT IF EXISTS embedding_jobs_cursor_check,
    DROP CONSTRAINT IF EXISTS embedding_jobs_version_check,
    DROP CONSTRAINT IF EXISTS embedding_jobs_attempts_check,
    DROP CONSTRAINT IF EXISTS embedding_jobs_idempotency_len_check,
    DROP CONSTRAINT IF EXISTS embedding_jobs_status_check,
    DROP CONSTRAINT IF EXISTS embedding_jobs_mode_check;

ALTER TABLE public.embedding_jobs
    DROP COLUMN IF EXISTS metadata,
    DROP COLUMN IF EXISTS updated_at,
    DROP COLUMN IF EXISTS version,
    DROP COLUMN IF EXISTS cursor_offset,
    DROP COLUMN IF EXISTS recovery_count,
    DROP COLUMN IF EXISTS last_error_at,
    DROP COLUMN IF EXISTS last_error_retryable,
    DROP COLUMN IF EXISTS last_error_code,
    DROP COLUMN IF EXISTS max_retry_age_s,
    DROP COLUMN IF EXISTS next_attempt_at,
    DROP COLUMN IF EXISTS max_attempts,
    DROP COLUMN IF EXISTS attempt_count,
    DROP COLUMN IF EXISTS lease_expires_at,
    DROP COLUMN IF EXISTS claimed_at,
    DROP COLUMN IF EXISTS worker_id,
    DROP COLUMN IF EXISTS idempotency_key,
    DROP COLUMN IF EXISTS word_ids,
    DROP COLUMN IF EXISTS mode,
    DROP COLUMN IF EXISTS task;
