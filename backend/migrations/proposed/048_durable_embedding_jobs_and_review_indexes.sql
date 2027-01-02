-- =============================================================================
-- Vocabist Migration 048 (PROPOSED — DO NOT APPLY WITHOUT OWNER APPROVAL)
-- Durable Embedding Jobs (JOB-01) & Review/Lookup Indexes (CR-02 / CR-03)
--
-- Safety:
--   * ADDITIVE ONLY — no existing rows are modified or deleted.
--   * Safe to run more than once (IF NOT EXISTS / CREATE OR REPLACE).
--   * Depends on migration 009 (public.embedding_jobs), 002 (public.words),
--     023 (words.entry_type), 030 (words.content_collection).
--   * Rollback: proposed/048_durable_embedding_jobs_and_review_indexes_rollback.sql
-- =============================================================================

-- ---------------------------------------------------------------------------
-- 1. JOB-01: Additive durability columns on public.embedding_jobs
-- ---------------------------------------------------------------------------
ALTER TABLE public.embedding_jobs
    ADD COLUMN IF NOT EXISTS task                 TEXT        NOT NULL DEFAULT 'embedding_generation',
    ADD COLUMN IF NOT EXISTS mode                 TEXT        NOT NULL DEFAULT 'missing',
    ADD COLUMN IF NOT EXISTS word_ids             JSONB,
    ADD COLUMN IF NOT EXISTS idempotency_key      TEXT,
    ADD COLUMN IF NOT EXISTS worker_id            TEXT,
    ADD COLUMN IF NOT EXISTS claimed_at           TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS lease_expires_at     TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS attempt_count        INTEGER     NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS max_attempts         INTEGER     NOT NULL DEFAULT 3,
    ADD COLUMN IF NOT EXISTS next_attempt_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS max_retry_age_s      INTEGER     NOT NULL DEFAULT 86400,
    ADD COLUMN IF NOT EXISTS last_error_code      TEXT,
    ADD COLUMN IF NOT EXISTS last_error_retryable BOOLEAN,
    ADD COLUMN IF NOT EXISTS last_error_at        TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS recovery_count       INTEGER     NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS cursor_offset        INTEGER     NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS version              BIGINT      NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS metadata             JSONB       NOT NULL DEFAULT '{}'::jsonb;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'embedding_jobs_mode_check') THEN
        ALTER TABLE public.embedding_jobs ADD CONSTRAINT embedding_jobs_mode_check
            CHECK (mode IN ('missing', 'stale', 'all', 'selected'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'embedding_jobs_status_check') THEN
        ALTER TABLE public.embedding_jobs ADD CONSTRAINT embedding_jobs_status_check
            CHECK (status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'embedding_jobs_idempotency_len_check') THEN
        ALTER TABLE public.embedding_jobs ADD CONSTRAINT embedding_jobs_idempotency_len_check
            CHECK (idempotency_key IS NULL OR length(idempotency_key) BETWEEN 1 AND 128);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'embedding_jobs_attempts_check') THEN
        ALTER TABLE public.embedding_jobs ADD CONSTRAINT embedding_jobs_attempts_check
            CHECK (attempt_count >= 0 AND max_attempts BETWEEN 1 AND 20);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'embedding_jobs_version_check') THEN
        ALTER TABLE public.embedding_jobs ADD CONSTRAINT embedding_jobs_version_check
            CHECK (version >= 1);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'embedding_jobs_cursor_check') THEN
        ALTER TABLE public.embedding_jobs ADD CONSTRAINT embedding_jobs_cursor_check
            CHECK (cursor_offset >= 0 AND recovery_count >= 0 AND max_retry_age_s >= 60);
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS embedding_jobs_idempotency
    ON public.embedding_jobs (admin_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS embedding_jobs_claimable
    ON public.embedding_jobs (next_attempt_at, created_at)
    WHERE status IN ('QUEUED', 'RUNNING');

CREATE INDEX IF NOT EXISTS embedding_jobs_lease_expiry
    ON public.embedding_jobs (lease_expires_at)
    WHERE status = 'RUNNING';

-- ---------------------------------------------------------------------------
-- 2. JOB-01: Atomic claim / lease / fenced CAS / recovery RPCs
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.embedding_job_create(p_job JSONB)
RETURNS TABLE (o_job JSONB, o_created BOOLEAN)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_id    TEXT := p_job->>'id';
    v_key   TEXT := NULLIF(p_job->>'idempotency_key', '');
    v_admin TEXT := p_job->>'admin_id';
    v_row   public.embedding_jobs%ROWTYPE;
    v_con   TEXT;
BEGIN
    IF jsonb_typeof(p_job) IS DISTINCT FROM 'object' OR v_id IS NULL THEN
        RAISE EXCEPTION 'VOCABIST_EMBEDDING_JOB_INVALID' USING ERRCODE = '22023';
    END IF;
    IF COALESCE(p_job->>'status', 'QUEUED') <> 'QUEUED' THEN
        RAISE EXCEPTION 'VOCABIST_EMBEDDING_JOB_INVALID_INITIAL_STATUS' USING ERRCODE = '22023';
    END IF;

    IF v_key IS NOT NULL THEN
        SELECT * INTO v_row
          FROM public.embedding_jobs j
         WHERE j.admin_id IS NOT DISTINCT FROM v_admin
           AND j.idempotency_key = v_key;
        IF FOUND THEN
            RETURN QUERY SELECT to_jsonb(v_row), FALSE;
            RETURN;
        END IF;
    END IF;

    BEGIN
        INSERT INTO public.embedding_jobs (
            id, task, status, mode, word_ids, idempotency_key,
            embedding_model, embedding_version,
            total_words, processed, successful, failed, skipped,
            admin_id, error,
            max_attempts, max_retry_age_s, next_attempt_at,
            metadata, created_at, updated_at
        ) VALUES (
            v_id,
            COALESCE(p_job->>'task', 'embedding_generation'),
            'QUEUED',
            COALESCE(p_job->>'mode', 'missing'),
            CASE WHEN jsonb_typeof(p_job->'word_ids') = 'array' THEN p_job->'word_ids' ELSE NULL END,
            v_key,
            COALESCE(p_job->>'embedding_model', 'nemotron-embed'),
            COALESCE(p_job->>'embedding_version', 'v1'),
            COALESCE((p_job->>'total_words')::INTEGER, 0),
            COALESCE((p_job->>'processed')::INTEGER, 0),
            COALESCE((p_job->>'successful')::INTEGER, 0),
            COALESCE((p_job->>'failed')::INTEGER, 0),
            COALESCE((p_job->>'skipped')::INTEGER, 0),
            v_admin,
            p_job->>'error',
            GREATEST(1, LEAST(20, COALESCE((p_job->>'max_attempts')::INTEGER, 3))),
            GREATEST(60, COALESCE((p_job->>'max_retry_age_s')::INTEGER, 86400)),
            COALESCE((p_job->>'next_attempt_at')::TIMESTAMPTZ, now()),
            CASE WHEN jsonb_typeof(p_job->'metadata') = 'object' THEN p_job->'metadata' ELSE '{}'::jsonb END,
            COALESCE((p_job->>'created_at')::TIMESTAMPTZ, now()),
            now()
        )
        ON CONFLICT (id) DO NOTHING
        RETURNING * INTO v_row;
    EXCEPTION WHEN unique_violation THEN
        GET STACKED DIAGNOSTICS v_con = CONSTRAINT_NAME;
        IF v_con = 'embedding_jobs_idempotency' THEN
            SELECT * INTO v_row
              FROM public.embedding_jobs j
             WHERE j.admin_id IS NOT DISTINCT FROM v_admin
               AND j.idempotency_key = v_key;
            RETURN QUERY SELECT to_jsonb(v_row), FALSE;
            RETURN;
        END IF;
        RAISE;
    END;

    IF v_row.id IS NOT NULL THEN
        RETURN QUERY SELECT to_jsonb(v_row), TRUE;
        RETURN;
    END IF;

    SELECT * INTO v_row FROM public.embedding_jobs j WHERE j.id = v_id;
    RETURN QUERY SELECT to_jsonb(v_row), FALSE;
END;
$$;

CREATE OR REPLACE FUNCTION public.embedding_job_claim(
    p_worker_id     TEXT,
    p_lease_seconds INTEGER     DEFAULT 120,
    p_now           TIMESTAMPTZ DEFAULT now(),
    p_job_id        TEXT        DEFAULT NULL
)
RETURNS SETOF public.embedding_jobs
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_lease INTERVAL := make_interval(secs => GREATEST(10, LEAST(3600, p_lease_seconds)));
    v_row   public.embedding_jobs%ROWTYPE;
BEGIN
    IF p_worker_id IS NULL OR length(trim(p_worker_id)) = 0 THEN
        RAISE EXCEPTION 'VOCABIST_WORKER_ID_REQUIRED' USING ERRCODE = '22023';
    END IF;

    -- First fail any expired/due jobs that exceeded max_attempts or max_retry_age_s
    PERFORM public.embedding_job_recover_expired(p_now);

    SELECT * INTO v_row
      FROM public.embedding_jobs j
     WHERE (p_job_id IS NULL OR j.id = p_job_id)
       AND j.attempt_count < j.max_attempts
       AND j.created_at + make_interval(secs => j.max_retry_age_s) >= p_now
       AND (
           (j.status = 'QUEUED' AND j.next_attempt_at <= p_now)
           OR (j.status = 'RUNNING' AND j.lease_expires_at IS NOT NULL AND j.lease_expires_at < p_now)
       )
     ORDER BY j.next_attempt_at ASC, j.created_at ASC, j.id ASC
     FOR UPDATE SKIP LOCKED
     LIMIT 1;

    IF NOT FOUND THEN
        RETURN;
    END IF;

    UPDATE public.embedding_jobs j
       SET status           = 'RUNNING',
           worker_id        = p_worker_id,
           claimed_at       = p_now,
           lease_expires_at = p_now + v_lease,
           started_at       = COALESCE(j.started_at, p_now),
           attempt_count    = j.attempt_count + 1,
           recovery_count   = j.recovery_count + CASE WHEN v_row.status = 'RUNNING' THEN 1 ELSE 0 END,
           version          = j.version + 1,
           updated_at       = p_now
     WHERE j.id = v_row.id
     RETURNING * INTO v_row;

    RETURN NEXT v_row;
END;
$$;

CREATE OR REPLACE FUNCTION public.embedding_job_heartbeat(
    p_job_id           TEXT,
    p_worker_id        TEXT,
    p_expected_version BIGINT,
    p_lease_seconds    INTEGER     DEFAULT 120,
    p_patch            JSONB       DEFAULT '{}'::jsonb,
    p_now              TIMESTAMPTZ DEFAULT now()
)
RETURNS TABLE (o_ok BOOLEAN, o_version BIGINT)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_lease   INTERVAL := make_interval(secs => GREATEST(10, LEAST(3600, p_lease_seconds)));
    v_version BIGINT;
BEGIN
    UPDATE public.embedding_jobs j
       SET lease_expires_at = p_now + v_lease,
           total_words      = COALESCE((p_patch->>'total_words')::INTEGER, j.total_words),
           processed        = COALESCE((p_patch->>'processed')::INTEGER, j.processed),
           successful       = COALESCE((p_patch->>'successful')::INTEGER, j.successful),
           failed           = COALESCE((p_patch->>'failed')::INTEGER, j.failed),
           skipped          = COALESCE((p_patch->>'skipped')::INTEGER, j.skipped),
           cursor_offset    = COALESCE((p_patch->>'cursor_offset')::INTEGER, j.cursor_offset),
           metadata         = CASE WHEN jsonb_typeof(p_patch->'metadata') = 'object'
                                   THEN j.metadata || (p_patch->'metadata')
                                   ELSE j.metadata END,
           version          = j.version + 1,
           updated_at       = p_now
     WHERE j.id = p_job_id
       AND j.status = 'RUNNING'
       AND j.worker_id = p_worker_id
       AND j.version = p_expected_version
     RETURNING j.version INTO v_version;

    IF FOUND THEN
        RETURN QUERY SELECT TRUE, v_version;
    ELSE
        RETURN QUERY SELECT FALSE, NULL::BIGINT;
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.embedding_job_finish(
    p_job_id           TEXT,
    p_worker_id        TEXT,
    p_expected_version BIGINT,
    p_status           TEXT,
    p_patch            JSONB       DEFAULT '{}'::jsonb,
    p_now              TIMESTAMPTZ DEFAULT now()
)
RETURNS TABLE (o_ok BOOLEAN, o_version BIGINT)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_version BIGINT;
BEGIN
    IF p_status NOT IN ('QUEUED', 'COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED') THEN
        RAISE EXCEPTION 'VOCABIST_EMBEDDING_JOB_BAD_STATUS' USING ERRCODE = '22023';
    END IF;

    UPDATE public.embedding_jobs j
       SET status               = p_status,
           worker_id            = NULL,
           lease_expires_at     = NULL,
           completed_at         = CASE WHEN p_status IN ('COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED')
                                       THEN COALESCE((p_patch->>'completed_at')::TIMESTAMPTZ, p_now)
                                       ELSE NULL END,
           duration_ms          = COALESCE((p_patch->>'duration_ms')::INTEGER, j.duration_ms),
           total_words          = COALESCE((p_patch->>'total_words')::INTEGER, j.total_words),
           processed            = COALESCE((p_patch->>'processed')::INTEGER, j.processed),
           successful           = COALESCE((p_patch->>'successful')::INTEGER, j.successful),
           failed               = COALESCE((p_patch->>'failed')::INTEGER, j.failed),
           skipped              = COALESCE((p_patch->>'skipped')::INTEGER, j.skipped),
           cursor_offset        = COALESCE((p_patch->>'cursor_offset')::INTEGER, j.cursor_offset),
           error                = CASE WHEN p_patch ? 'error' THEN p_patch->>'error' ELSE j.error END,
           last_error_code      = CASE WHEN p_patch ? 'last_error_code' THEN p_patch->>'last_error_code' ELSE j.last_error_code END,
           last_error_retryable = CASE WHEN p_patch ? 'last_error_retryable' THEN (p_patch->>'last_error_retryable')::BOOLEAN ELSE j.last_error_retryable END,
           last_error_at        = CASE WHEN p_patch ? 'last_error_at' THEN (p_patch->>'last_error_at')::TIMESTAMPTZ ELSE j.last_error_at END,
           next_attempt_at      = CASE WHEN p_status = 'QUEUED'
                                       THEN COALESCE((p_patch->>'next_attempt_at')::TIMESTAMPTZ, p_now)
                                       ELSE j.next_attempt_at END,
           metadata             = CASE WHEN jsonb_typeof(p_patch->'metadata') = 'object'
                                       THEN j.metadata || (p_patch->'metadata')
                                       ELSE j.metadata END,
           version              = j.version + 1,
           updated_at           = p_now
     WHERE j.id = p_job_id
       AND j.status = 'RUNNING'
       AND j.worker_id = p_worker_id
       AND j.version = p_expected_version
     RETURNING j.version INTO v_version;

    IF FOUND THEN
        RETURN QUERY SELECT TRUE, v_version;
    ELSE
        RETURN QUERY SELECT FALSE, NULL::BIGINT;
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.embedding_job_recover_expired(p_now TIMESTAMPTZ DEFAULT now())
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_failed   INTEGER := 0;
    v_requeued INTEGER := 0;
BEGIN
    -- Terminal failure for jobs that exhausted max_attempts or exceeded max_retry_age_s
    UPDATE public.embedding_jobs j
       SET status               = 'FAILED',
           worker_id            = NULL,
           lease_expires_at     = NULL,
           completed_at         = p_now,
           last_error_code      = CASE WHEN j.attempt_count >= j.max_attempts
                                       THEN 'LEASE_EXPIRED_MAX_ATTEMPTS'
                                       ELSE 'MAX_RETRY_AGE_EXCEEDED' END,
           last_error_retryable = FALSE,
           last_error_at        = p_now,
           error                = COALESCE(j.error, 'Abandoned job exceeded retry limit or maximum retry age'),
           version              = j.version + 1,
           updated_at           = p_now
     WHERE j.status IN ('QUEUED', 'RUNNING')
       AND (j.status = 'QUEUED' OR (j.lease_expires_at IS NOT NULL AND j.lease_expires_at < p_now))
       AND (
           j.attempt_count >= j.max_attempts
           OR j.created_at + make_interval(secs => j.max_retry_age_s) < p_now
       );
    GET DIAGNOSTICS v_failed = ROW_COUNT;

    -- Re-queue recoverable abandoned RUNNING jobs
    UPDATE public.embedding_jobs j
       SET status           = 'QUEUED',
           worker_id        = NULL,
           lease_expires_at = NULL,
           recovery_count   = j.recovery_count + 1,
           next_attempt_at  = p_now,
           last_error_code  = COALESCE(j.last_error_code, 'LEASE_EXPIRED_RECOVERED'),
           last_error_at    = p_now,
           version          = j.version + 1,
           updated_at       = p_now
     WHERE j.status = 'RUNNING'
       AND j.lease_expires_at IS NOT NULL
       AND j.lease_expires_at < p_now
       AND j.attempt_count < j.max_attempts
       AND j.created_at + make_interval(secs => j.max_retry_age_s) >= p_now;
    GET DIAGNOSTICS v_requeued = ROW_COUNT;

    RETURN v_failed + v_requeued;
END;
$$;

REVOKE EXECUTE ON FUNCTION public.embedding_job_create(JSONB) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION public.embedding_job_claim(TEXT, INTEGER, TIMESTAMPTZ, TEXT) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION public.embedding_job_heartbeat(TEXT, TEXT, BIGINT, INTEGER, JSONB, TIMESTAMPTZ) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION public.embedding_job_finish(TEXT, TEXT, BIGINT, TEXT, JSONB, TIMESTAMPTZ) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION public.embedding_job_recover_expired(TIMESTAMPTZ) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.embedding_job_create(JSONB) TO service_role;
GRANT EXECUTE ON FUNCTION public.embedding_job_claim(TEXT, INTEGER, TIMESTAMPTZ, TEXT) TO service_role;
GRANT EXECUTE ON FUNCTION public.embedding_job_heartbeat(TEXT, TEXT, BIGINT, INTEGER, JSONB, TIMESTAMPTZ) TO service_role;
GRANT EXECUTE ON FUNCTION public.embedding_job_finish(TEXT, TEXT, BIGINT, TEXT, JSONB, TIMESTAMPTZ) TO service_role;
GRANT EXECUTE ON FUNCTION public.embedding_job_recover_expired(TIMESTAMPTZ) TO service_role;

-- ---------------------------------------------------------------------------
-- 3. CR-02: Database-side review filtering & deterministic pagination indexes
-- ---------------------------------------------------------------------------
ALTER TABLE public.words
    ADD COLUMN IF NOT EXISTS quality_codes TEXT[];

CREATE INDEX IF NOT EXISTS words_status_created_id_idx
    ON public.words (status, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS words_status_entry_type_created_id_idx
    ON public.words (status, entry_type, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS words_status_collection_created_id_idx
    ON public.words (status, content_collection, created_at DESC, id DESC)
    WHERE content_collection IS NOT NULL;

CREATE INDEX IF NOT EXISTS words_quality_codes_gin_idx
    ON public.words USING GIN (quality_codes)
    WHERE quality_codes IS NOT NULL;
