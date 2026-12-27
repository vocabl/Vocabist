-- Functional verification for proposed migration 033 (runs inside rollback transaction).
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'learner_error_events',
        'learner_confusion_pairs',
        'learner_remediation_history'
    ] LOOP
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || tbl)::regclass) THEN
            RAISE EXCEPTION 'RLS not enabled on %', tbl;
        END IF;
        IF has_table_privilege('anon', 'public.' || tbl, 'SELECT') THEN
            RAISE EXCEPTION 'anon must not have SELECT on %', tbl;
        END IF;
        IF has_table_privilege('authenticated', 'public.' || tbl, 'SELECT') THEN
            RAISE EXCEPTION 'authenticated must not have SELECT on %', tbl;
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public' AND tablename = tbl
        ) THEN
            RAISE EXCEPTION 'Missing RLS policy on %', tbl;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.learner_error_events'::regclass
          AND contype = 'f'
          AND confrelid = 'public.words'::regclass
    ) THEN
        RAISE EXCEPTION 'Missing words FK on learner_error_events';
    END IF;

    FOREACH tbl IN ARRAY ARRAY[
        'learner_error_events_id_seq',
        'learner_remediation_history_id_seq'
    ] LOOP
        IF has_sequence_privilege('anon', 'public.' || tbl, 'USAGE')
           OR has_sequence_privilege('anon', 'public.' || tbl, 'SELECT')
           OR has_sequence_privilege('anon', 'public.' || tbl, 'UPDATE') THEN
            RAISE EXCEPTION 'anon must not have sequence privileges on %', tbl;
        END IF;
        IF has_sequence_privilege('authenticated', 'public.' || tbl, 'USAGE')
           OR has_sequence_privilege('authenticated', 'public.' || tbl, 'SELECT')
           OR has_sequence_privilege('authenticated', 'public.' || tbl, 'UPDATE') THEN
            RAISE EXCEPTION 'authenticated must not have sequence privileges on %', tbl;
        END IF;
        IF NOT has_sequence_privilege('service_role', 'public.' || tbl, 'USAGE')
           OR NOT has_sequence_privilege('service_role', 'public.' || tbl, 'SELECT') THEN
            RAISE EXCEPTION 'service_role must have USAGE, SELECT on %', tbl;
        END IF;
    END LOOP;
END $$;
