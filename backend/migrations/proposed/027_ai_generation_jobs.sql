-- ============================================================
-- MIGRATION 027 (PROPOSED, needs owner approval): durable AI generation jobs
-- Project  : Vocabist -> Supabase
-- Purpose  : Admin vocabulary-generation jobs were JSON files on the API instance's disk.
--            Render has no persistent disk, so every deploy or restart lost running jobs
--            and their history, and several instances could not share them. This table
--            holds the job records; the API claims, renews and releases worker leases and
--            records progress through versioned compare-and-swap updates, so a job survives
--            restarts and deployments and two instances can never both run it or overwrite
--            each other's state.
-- Safety   : Additive (one table, six functions). No existing row is read or changed.
--            Safe to run more than once. Job records hold settings, counters, word ids and
--            logs; no vocabulary content and no learner data.
-- Depends  : nothing (job.admin_id is the admin's user id as text; no foreign key, so
--            deleting an account never blocks on job history).
-- Run via  : Supabase SQL editor (one transaction), after owner approval. Kept outside
--            the reviewed production sequence (tools/prod_migrate.py) until the owner adds
--            it. Without it the API keeps the previous behaviour (job files on the
--            instance) and reports job_store = "file" in GET /api/admin/ai/jobs.
-- Legacy   : existing job files are imported with POST /api/admin/ai/jobs/import-legacy
--            (dry run by default; inserts only, never overwrites, never deletes files).
-- Rollback : proposed/027_ai_generation_jobs_rollback.sql (keeps the rows in a renamed
--            table; the API falls back to the file store).
-- ============================================================

CREATE TABLE IF NOT EXISTS public.ai_generation_jobs (
    id                 TEXT        PRIMARY KEY CHECK (id ~ '^[A-Za-z0-9_-]{1,64}$'),
    task               TEXT        NOT NULL DEFAULT 'vocabulary_generation',
    status             TEXT        NOT NULL
                       CHECK (status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED')),
    admin_id           TEXT,
    settings_signature TEXT,
    idempotency_key    TEXT        CHECK (idempotency_key IS NULL OR length(idempotency_key) BETWEEN 1 AND 128),
    requested_count    INTEGER     NOT NULL CHECK (requested_count BETWEEN 0 AND 100000),
    valid_count        INTEGER     NOT NULL DEFAULT 0,
    worker_id          TEXT,
    lease_expires_at   TIMESTAMPTZ,
    version            BIGINT      NOT NULL DEFAULT 1 CHECK (version >= 1),
    job                JSONB       NOT NULL CHECK (jsonb_typeof(job) = 'object'),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ai_generation_jobs_no_overshoot CHECK (valid_count >= 0 AND valid_count <= requested_count),
    CONSTRAINT ai_generation_jobs_running_has_worker CHECK (status <> 'RUNNING' OR worker_id IS NOT NULL)
);
COMMENT ON TABLE public.ai_generation_jobs IS
    'Admin AI vocabulary-generation jobs (migration 027). API (service_role) only; written through ai_job_* functions.';

-- One QUEUED/RUNNING job per settings: two jobs would compete for the same words.
CREATE UNIQUE INDEX IF NOT EXISTS ai_generation_jobs_one_active_per_settings
    ON public.ai_generation_jobs (settings_signature)
    WHERE status IN ('QUEUED', 'RUNNING') AND settings_signature IS NOT NULL;
-- A retried create request (same admin, same Idempotency-Key) returns the first job.
CREATE UNIQUE INDEX IF NOT EXISTS ai_generation_jobs_idempotency
    ON public.ai_generation_jobs (admin_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS ai_generation_jobs_created_at ON public.ai_generation_jobs (created_at DESC, id);
CREATE INDEX IF NOT EXISTS ai_generation_jobs_active_lease
    ON public.ai_generation_jobs (lease_expires_at) WHERE status IN ('QUEUED', 'RUNNING');

ALTER TABLE public.ai_generation_jobs ENABLE ROW LEVEL SECURITY;   -- no policies: API (service_role) only

-- ------------------------------------------------------------------ create
CREATE OR REPLACE FUNCTION public.ai_job_create(p_job JSONB)
RETURNS TABLE (o_job JSONB, o_version BIGINT, o_created BOOLEAN)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_id    TEXT := p_job->>'id';
    v_key   TEXT := NULLIF(p_job->>'idempotency_key', '');
    v_admin TEXT := p_job->>'admin_id';
    v_con   TEXT;
BEGIN
    IF jsonb_typeof(p_job) IS DISTINCT FROM 'object' OR v_id IS NULL THEN
        RAISE EXCEPTION 'VOCABIST_JOB_INVALID' USING ERRCODE = '22023';
    END IF;
    IF v_key IS NOT NULL THEN
        RETURN QUERY SELECT j.job, j.version, FALSE FROM public.ai_generation_jobs j
                      WHERE j.admin_id IS NOT DISTINCT FROM v_admin AND j.idempotency_key = v_key;
        IF FOUND THEN RETURN; END IF;
    END IF;
    BEGIN
        RETURN QUERY
        INSERT INTO public.ai_generation_jobs AS j
            (id, task, status, admin_id, settings_signature, idempotency_key, requested_count,
             valid_count, worker_id, lease_expires_at, job, created_at)
        VALUES (v_id, COALESCE(p_job->>'task', 'vocabulary_generation'), p_job->>'status', v_admin,
                NULLIF(p_job->>'settings_signature', ''), v_key, (p_job->>'requested_count')::INTEGER,
                COALESCE((p_job->>'valid_count')::INTEGER, 0), NULLIF(p_job->>'worker_id', ''),
                CASE WHEN jsonb_typeof(p_job->'lease_expires_ts') = 'number'
                     THEN to_timestamp((p_job->>'lease_expires_ts')::DOUBLE PRECISION) END,
                p_job, COALESCE((p_job->>'created_at')::TIMESTAMPTZ, now()))
        ON CONFLICT (id) DO NOTHING
        RETURNING j.job, j.version, TRUE;
    EXCEPTION WHEN unique_violation THEN
        GET STACKED DIAGNOSTICS v_con = CONSTRAINT_NAME;
        IF v_con = 'ai_generation_jobs_idempotency' THEN       -- lost a race with the same request
            RETURN QUERY SELECT j.job, j.version, FALSE FROM public.ai_generation_jobs j
                          WHERE j.admin_id IS NOT DISTINCT FROM v_admin AND j.idempotency_key = v_key;
            RETURN;
        END IF;
        RAISE;                                                  -- one-active-per-settings: the caller reports 409
    END;
    IF FOUND THEN RETURN; END IF;
    RETURN QUERY SELECT j.job, j.version, FALSE FROM public.ai_generation_jobs j WHERE j.id = v_id;
END;
$$;

-- ------------------------------------------------------------------ compare-and-swap update
-- Applies only when the stored version is the one the caller read; a COMPLETED or
-- CANCELLED job never changes status. Returns no row on a conflict (caller re-reads).
CREATE OR REPLACE FUNCTION public.ai_job_cas(p_id TEXT, p_expected_version BIGINT, p_job JSONB)
RETURNS TABLE (o_job JSONB, o_version BIGINT)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF jsonb_typeof(p_job) IS DISTINCT FROM 'object' OR (p_job->>'id') IS DISTINCT FROM p_id THEN
        RAISE EXCEPTION 'VOCABIST_JOB_INVALID' USING ERRCODE = '22023';
    END IF;
    RETURN QUERY
    UPDATE public.ai_generation_jobs AS j
       SET job                = p_job,
           status             = p_job->>'status',
           settings_signature = NULLIF(p_job->>'settings_signature', ''),
           valid_count        = COALESCE((p_job->>'valid_count')::INTEGER, 0),
           worker_id          = NULLIF(p_job->>'worker_id', ''),
           lease_expires_at   = CASE WHEN jsonb_typeof(p_job->'lease_expires_ts') = 'number'
                                     THEN to_timestamp((p_job->>'lease_expires_ts')::DOUBLE PRECISION) END,
           version            = j.version + 1,
           updated_at         = now()
     WHERE j.id = p_id
       AND j.version = p_expected_version
       AND (j.status NOT IN ('COMPLETED', 'CANCELLED') OR j.status = p_job->>'status')
    RETURNING j.job, j.version;
END;
$$;

-- ------------------------------------------------------------------ reads
CREATE OR REPLACE FUNCTION public.ai_job_get(p_id TEXT)
RETURNS TABLE (o_job JSONB, o_version BIGINT)
LANGUAGE sql STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
    SELECT j.job, j.version FROM public.ai_generation_jobs j WHERE j.id = p_id;
$$;

CREATE OR REPLACE FUNCTION public.ai_job_status(p_id TEXT)
RETURNS TABLE (o_status TEXT, o_worker_id TEXT, o_version BIGINT, o_lease_expires_at TIMESTAMPTZ)
LANGUAGE sql STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
    SELECT j.status, j.worker_id, j.version, j.lease_expires_at FROM public.ai_generation_jobs j WHERE j.id = p_id;
$$;

-- Newest first, without the bulky in-job dedupe list (seen_count instead).
CREATE OR REPLACE FUNCTION public.ai_job_list(p_limit INTEGER, p_active_only BOOLEAN DEFAULT FALSE)
RETURNS TABLE (o_job JSONB, o_version BIGINT)
LANGUAGE sql STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
    SELECT (j.job - 'seen_keys')
           || jsonb_build_object('seen_count',
                  CASE WHEN jsonb_typeof(j.job->'seen_keys') = 'array'
                       THEN jsonb_array_length(j.job->'seen_keys') ELSE 0 END),
           j.version
      FROM public.ai_generation_jobs j
     WHERE NOT p_active_only OR j.status IN ('QUEUED', 'RUNNING')
     ORDER BY j.created_at DESC, j.id
     LIMIT LEAST(GREATEST(COALESCE(p_limit, 100), 1), 1000);
$$;

-- ------------------------------------------------------------------ legacy import
-- Inserts a job-file record unless its id exists. Never updates. TRUE when inserted.
CREATE OR REPLACE FUNCTION public.ai_job_import(p_job JSONB)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_n INTEGER;
BEGIN
    IF jsonb_typeof(p_job) IS DISTINCT FROM 'object' OR (p_job->>'id') IS NULL THEN
        RAISE EXCEPTION 'VOCABIST_JOB_INVALID' USING ERRCODE = '22023';
    END IF;
    INSERT INTO public.ai_generation_jobs
        (id, task, status, admin_id, settings_signature, idempotency_key, requested_count,
         valid_count, worker_id, lease_expires_at, job, created_at)
    VALUES (p_job->>'id', COALESCE(p_job->>'task', 'vocabulary_generation'), p_job->>'status',
            p_job->>'admin_id', NULLIF(p_job->>'settings_signature', ''), NULL,
            (p_job->>'requested_count')::INTEGER, COALESCE((p_job->>'valid_count')::INTEGER, 0),
            NULLIF(p_job->>'worker_id', ''), NULL, p_job,
            COALESCE((p_job->>'created_at')::TIMESTAMPTZ, now()))
    ON CONFLICT (id) DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n = 1;
END;
$$;

-- ------------------------------------------------------------------ privileges
DO $$
DECLARE
    f TEXT;
BEGIN
    EXECUTE 'REVOKE ALL ON public.ai_generation_jobs FROM PUBLIC';
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        EXECUTE 'REVOKE ALL ON public.ai_generation_jobs FROM anon';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        EXECUTE 'REVOKE ALL ON public.ai_generation_jobs FROM authenticated';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        EXECUTE 'REVOKE ALL ON public.ai_generation_jobs FROM service_role';
        EXECUTE 'GRANT SELECT, INSERT, UPDATE ON public.ai_generation_jobs TO service_role';   -- no DELETE: history stays
    END IF;
    FOREACH f IN ARRAY ARRAY[
        'public.ai_job_create(jsonb)', 'public.ai_job_cas(text, bigint, jsonb)', 'public.ai_job_get(text)',
        'public.ai_job_status(text)', 'public.ai_job_list(integer, boolean)', 'public.ai_job_import(jsonb)'
    ] LOOP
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
END
$$;
