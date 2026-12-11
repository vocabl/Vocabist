-- Functional check of migration 027, run by tools/prod_migrate.py m027 AFTER the migration.
-- Everything happens inside one transaction that ends in ROLLBACK: no row is left behind, no existing
-- row is read or changed (the probe ids start with "m027_verify_" and cannot collide with real job ids,
-- which come from vocab_generation.new_job_record). Any failed expectation raises and aborts.
BEGIN;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
DO $$
DECLARE
    r RECORD;
    j JSONB;
    n INTEGER;
    b BOOLEAN;
BEGIN
    -- create + version 1
    SELECT * INTO r FROM public.ai_job_create(jsonb_build_object(
        'id', 'm027_verify_a', 'status', 'QUEUED', 'requested_count', 5, 'valid_count', 0,
        'settings_signature', 'm027-verify-signature', 'idempotency_key', 'm027-verify-key', 'admin_id', 'm027-verify'));
    IF NOT r.o_created OR r.o_version <> 1 THEN RAISE EXCEPTION 'M027_CHECK create: %', row_to_json(r); END IF;

    -- idempotency: the same admin + key returns the first job, creates nothing
    SELECT * INTO r FROM public.ai_job_create(jsonb_build_object(
        'id', 'm027_verify_b', 'status', 'QUEUED', 'requested_count', 5,
        'settings_signature', 'm027-verify-other', 'idempotency_key', 'm027-verify-key', 'admin_id', 'm027-verify'));
    IF r.o_created OR r.o_job->>'id' <> 'm027_verify_a' THEN RAISE EXCEPTION 'M027_CHECK idempotency'; END IF;

    -- one QUEUED/RUNNING job per settings
    BEGIN
        PERFORM public.ai_job_create(jsonb_build_object(
            'id', 'm027_verify_c', 'status', 'QUEUED', 'requested_count', 5,
            'settings_signature', 'm027-verify-signature', 'admin_id', 'm027-verify'));
        RAISE EXCEPTION 'M027_CHECK one-active-per-settings not enforced';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;

    -- lease claim through compare-and-swap: version 1 -> 2
    SELECT o_job INTO j FROM public.ai_job_get('m027_verify_a');
    j := j || jsonb_build_object('status', 'RUNNING', 'worker_id', 'm027-worker-1',
                                 'lease_expires_ts', extract(epoch FROM now()) + 900);
    SELECT * INTO r FROM public.ai_job_cas('m027_verify_a', 1, j);
    IF r.o_version IS DISTINCT FROM 2 THEN RAISE EXCEPTION 'M027_CHECK claim'; END IF;

    -- a second worker holding the old version loses: no row, nothing changes
    SELECT count(*) INTO n FROM public.ai_job_cas('m027_verify_a', 1,
        j || jsonb_build_object('worker_id', 'm027-worker-2'));
    IF n <> 0 THEN RAISE EXCEPTION 'M027_CHECK stale compare-and-swap was applied'; END IF;
    SELECT * INTO r FROM public.ai_job_status('m027_verify_a');
    IF r.o_worker_id <> 'm027-worker-1' OR r.o_version <> 2 OR r.o_lease_expires_at IS NULL THEN
        RAISE EXCEPTION 'M027_CHECK lease state'; END IF;

    -- RUNNING needs a worker
    BEGIN
        PERFORM public.ai_job_cas('m027_verify_a', 2, j - 'worker_id');
        RAISE EXCEPTION 'M027_CHECK running-without-worker accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;

    -- valid_count can never exceed requested_count
    BEGIN
        PERFORM public.ai_job_cas('m027_verify_a', 2, j || jsonb_build_object('valid_count', 6));
        RAISE EXCEPTION 'M027_CHECK overshoot accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;

    -- finish, then a COMPLETED job never changes status again
    SELECT * INTO r FROM public.ai_job_cas('m027_verify_a', 2,
        j || jsonb_build_object('status', 'COMPLETED', 'valid_count', 5, 'worker_id', NULL, 'lease_expires_ts', NULL));
    IF r.o_version IS DISTINCT FROM 3 THEN RAISE EXCEPTION 'M027_CHECK complete'; END IF;
    SELECT count(*) INTO n FROM public.ai_job_cas('m027_verify_a', 3, j);
    IF n <> 0 THEN RAISE EXCEPTION 'M027_CHECK completed job was reopened'; END IF;

    -- once finished, the settings can be used again
    SELECT * INTO r FROM public.ai_job_create(jsonb_build_object(
        'id', 'm027_verify_d', 'status', 'QUEUED', 'requested_count', 5,
        'settings_signature', 'm027-verify-signature', 'admin_id', 'm027-verify'));
    IF NOT r.o_created THEN RAISE EXCEPTION 'M027_CHECK settings not released'; END IF;

    -- legacy import is insert-only
    SELECT public.ai_job_import(jsonb_build_object('id', 'm027_verify_a', 'status', 'FAILED', 'requested_count', 1)) INTO b;
    IF b THEN RAISE EXCEPTION 'M027_CHECK import overwrote a job'; END IF;
    SELECT (o_job->>'status') = 'COMPLETED' INTO b FROM public.ai_job_get('m027_verify_a');
    IF NOT b THEN RAISE EXCEPTION 'M027_CHECK import changed a job'; END IF;

    -- list: newest first, without the dedupe list
    SELECT count(*) INTO n FROM public.ai_job_list(10, TRUE) WHERE o_job->>'id' LIKE 'm027_verify_%';
    IF n <> 1 THEN RAISE EXCEPTION 'M027_CHECK active list (% rows)', n; END IF;

    RAISE NOTICE 'M027_FUNCTIONAL_OK';
END
$$;
ROLLBACK;
