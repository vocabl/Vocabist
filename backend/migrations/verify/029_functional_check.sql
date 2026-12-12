-- Functional check of migration 029, run by tools/prod_migrate.py m029 AFTER the migration.
-- Everything happens inside one transaction that ends in ROLLBACK: no row is left behind and no existing row is
-- read or changed (every key, task, model and lease name used here starts with "m029"). Any failed expectation
-- raises and aborts.
BEGIN;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
DO $$
DECLARE
    r RECORD;
    v BIGINT;
    ok BOOLEAN;
    n INTEGER;
    id1 UUID := '00000000-0000-4000-8000-000000000291';
    id2 UUID := '00000000-0000-4000-8000-000000000292';
    id3 UUID := '00000000-0000-4000-8000-000000000293';
BEGIN
    PERFORM 1 FROM public.ai_state_probe() WHERE o_schema_version = 29;
    IF NOT FOUND THEN RAISE EXCEPTION 'M029_CHECK probe'; END IF;

    -- settings: create, compare-and-swap, stale write refused, audit, delete
    SELECT o_version INTO v FROM public.ai_setting_put('budget:m029_verify', '{"daily_tokens": 100, "enabled": true}', 0, 'm029-verify');
    IF v <> 1 THEN RAISE EXCEPTION 'M029_CHECK create'; END IF;
    SELECT o_version INTO v FROM public.ai_setting_put('budget:m029_verify', '{"daily_tokens": 150, "enabled": true}', 1, 'm029-verify');
    IF v <> 2 THEN RAISE EXCEPTION 'M029_CHECK update'; END IF;
    BEGIN
        PERFORM public.ai_setting_put('budget:m029_verify', '{"daily_tokens": 1}', 1, 'm029-verify');
        RAISE EXCEPTION 'M029_CHECK stale write accepted';
    EXCEPTION WHEN SQLSTATE 'VS409' THEN NULL;
    END;
    BEGIN
        PERFORM public.ai_setting_put('routing:m029_verify', '{"note": "nvapi-0123456789"}', 0, 'm029-verify');
        RAISE EXCEPTION 'M029_CHECK credential-like value accepted';
    EXCEPTION WHEN SQLSTATE '22023' THEN NULL;
    END;
    SELECT count(*) INTO n FROM public.ai_settings_audit_list('budget:m029_verify', 10);
    IF n <> 2 THEN RAISE EXCEPTION 'M029_CHECK audit rows %', n; END IF;

    -- budget: limit 150 from the admin row; reserve 100, refuse 60, settle 40, then 60 fits
    SELECT * INTO r FROM public.ai_budget_reserve(id1, 'm029_verify', 100, NULL, NULL, 60, 'm029-req-1');
    IF NOT r.o_granted OR r.o_limit <> 150 OR r.o_limit_source <> 'admin' OR r.o_reserved <> 100 THEN
        RAISE EXCEPTION 'M029_CHECK reserve %', row_to_json(r); END IF;
    SELECT * INTO r FROM public.ai_budget_reserve(id1, 'm029_verify', 100, NULL, NULL, 60, 'm029-req-1');
    IF NOT r.o_granted OR r.o_reserved <> 100 THEN RAISE EXCEPTION 'M029_CHECK idempotent reserve'; END IF;
    BEGIN
        PERFORM public.ai_budget_reserve(id1, 'm029_verify', 99, NULL, NULL, 60, 'm029-req-1');
        RAISE EXCEPTION 'M029_CHECK conflicting reuse accepted';
    EXCEPTION WHEN SQLSTATE 'VS409' THEN NULL;
    END;
    SELECT * INTO r FROM public.ai_budget_reserve(id2, 'm029_verify', 60, NULL, NULL, 60, 'm029-req-2');
    IF r.o_granted THEN RAISE EXCEPTION 'M029_CHECK over-limit reservation granted'; END IF;
    SELECT * INTO r FROM public.ai_budget_finalize(id1, 'settle', 40, FALSE,
        jsonb_build_object('id', '00000000-0000-4000-8000-0000000002a1', 'ts', now(), 'task', 'm029_verify',
                           'provider', 'nvidia', 'model', 'm029-model', 'success', true, 'total_tokens', 40));
    IF NOT r.o_applied OR r.o_charged <> 40 THEN RAISE EXCEPTION 'M029_CHECK settle'; END IF;
    SELECT * INTO r FROM public.ai_budget_finalize(id1, 'settle', 40, FALSE, NULL);
    IF r.o_applied THEN RAISE EXCEPTION 'M029_CHECK double settle applied'; END IF;
    SELECT * INTO r FROM public.ai_budget_reserve(id2, 'm029_verify', 60, NULL, NULL, 60, 'm029-req-2');
    IF NOT r.o_granted THEN RAISE EXCEPTION 'M029_CHECK released capacity not reusable'; END IF;
    -- uncertain charges the full reservation and is never released; a late settle reconciles once
    SELECT * INTO r FROM public.ai_budget_finalize(id2, 'uncertain', NULL, NULL, NULL);
    IF r.o_charged <> 60 OR r.o_status <> 'UNCERTAIN' THEN RAISE EXCEPTION 'M029_CHECK uncertain'; END IF;
    SELECT * INTO r FROM public.ai_budget_finalize(id2, 'release', NULL, NULL, NULL);
    IF r.o_applied THEN RAISE EXCEPTION 'M029_CHECK uncertain charge released'; END IF;
    SELECT * INTO r FROM public.ai_budget_finalize(id2, 'settle', 10, TRUE, NULL);
    IF r.o_applied OR r.o_charged <> 60 THEN RAISE EXCEPTION 'M029_CHECK an estimate lowered an uncertain charge'; END IF;
    SELECT * INTO r FROM public.ai_budget_reserve(id1, 'm029_verify', 100, NULL, NULL, 60, 'm029-req-1');
    IF r.o_granted OR r.o_status <> 'SETTLED' THEN RAISE EXCEPTION 'M029_CHECK finished reservation re-granted'; END IF;
    SELECT * INTO r FROM public.ai_budget_finalize(id2, 'settle', 10, FALSE, NULL);
    IF NOT r.o_applied OR r.o_charged <> 10 THEN RAISE EXCEPTION 'M029_CHECK late reconciliation'; END IF;
    SELECT o_consumed, o_reserved INTO r FROM public.ai_budget_status(NULL) WHERE o_task = 'm029_verify';
    IF r.o_consumed <> 50 OR r.o_reserved <> 0 THEN RAISE EXCEPTION 'M029_CHECK counters %', row_to_json(r); END IF;
    SELECT * INTO r FROM public.ai_budget_reserve(id3, 'm029_verify', 5, NULL, NULL, 60, 'm029-req-3');
    SELECT * INTO r FROM public.ai_budget_finalize(id3, 'release', NULL, NULL, NULL);
    IF r.o_charged <> 0 OR r.o_status <> 'RELEASED' THEN RAISE EXCEPTION 'M029_CHECK release'; END IF;

    -- usage: monitor scope derived from the task, duplicate ids counted once
    ok := public.ai_usage_record(jsonb_build_object('id', '00000000-0000-4000-8000-0000000002b1', 'ts', now(),
              'task', 'model_health_check', 'provider', 'nvidia', 'model', 'm029-model', 'success', true));
    IF NOT ok THEN RAISE EXCEPTION 'M029_CHECK usage insert'; END IF;
    ok := public.ai_usage_record(jsonb_build_object('id', '00000000-0000-4000-8000-0000000002b1', 'ts', now(),
              'task', 'model_health_check', 'provider', 'nvidia', 'model', 'm029-model', 'success', true));
    IF ok THEN RAISE EXCEPTION 'M029_CHECK duplicate usage id inserted'; END IF;
    SELECT count(*) INTO n FROM public.ai_usage_summary('monitor', now() - interval '1 hour') WHERE o_model = 'm029-model';
    IF n <> 1 THEN RAISE EXCEPTION 'M029_CHECK monitor scope'; END IF;
    SELECT count(*) INTO n FROM public.ai_usage_summary('app', now() - interval '1 hour') WHERE o_model = 'm029-model' AND o_task = 'model_health_check';
    IF n <> 0 THEN RAISE EXCEPTION 'M029_CHECK monitor usage in app scope'; END IF;

    -- circuit breaker: opens at the threshold, exactly one half-open probe
    PERFORM public.ai_model_record('m029-model', FALSE, 10, 'timeout', 'timeout', TRUE, 2);
    SELECT * INTO r FROM public.ai_model_record('m029-model', FALSE, 10, 'timeout', 'timeout', TRUE, 2);
    IF r.o_cb_opened_at IS NULL THEN RAISE EXCEPTION 'M029_CHECK circuit did not open'; END IF;
    IF public.ai_circuit_try_probe('m029-model', 'm029-a', 3600) THEN RAISE EXCEPTION 'M029_CHECK probe before cooldown'; END IF;
    UPDATE public.ai_model_runtime SET cb_opened_at = now() - interval '2 hours' WHERE model_key = 'm029-model';
    IF NOT public.ai_circuit_try_probe('m029-model', 'm029-a', 60) THEN RAISE EXCEPTION 'M029_CHECK probe slot'; END IF;
    IF public.ai_circuit_try_probe('m029-model', 'm029-b', 60) THEN RAISE EXCEPTION 'M029_CHECK second probe'; END IF;
    PERFORM public.ai_model_record('m029-model', TRUE, 5, NULL, NULL, FALSE, 2);
    SELECT o_cb_opened_at IS NULL INTO ok FROM public.ai_model_runtime_list() WHERE o_model = 'm029-model';
    IF NOT ok THEN RAISE EXCEPTION 'M029_CHECK success did not close'; END IF;

    -- monitor state, history, leases
    PERFORM public.ai_monitor_state_save('{"m029-model": {"status": "AVAILABLE"}}');
    PERFORM public.ai_monitor_history_add(jsonb_build_object('ts', now(), 'model', 'm029-model', 'status', 'AVAILABLE'));
    SELECT count(*) INTO n FROM public.ai_monitor_history_list('m029-model', 10);
    IF n <> 1 THEN RAISE EXCEPTION 'M029_CHECK history'; END IF;
    IF NOT public.ai_lease_acquire('m029-lease', 'm029-a', 60) THEN RAISE EXCEPTION 'M029_CHECK lease'; END IF;
    IF public.ai_lease_acquire('m029-lease', 'm029-b', 60) THEN RAISE EXCEPTION 'M029_CHECK lease stolen'; END IF;
    IF NOT public.ai_lease_release('m029-lease', 'm029-a') THEN RAISE EXCEPTION 'M029_CHECK lease release'; END IF;

    RAISE NOTICE 'M029_FUNCTIONAL_OK';
END
$$;
ROLLBACK;
