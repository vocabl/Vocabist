-- Functional verification for proposed migration 033 (runs inside rollback transaction).
DO $$
BEGIN
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.learner_error_events'::regclass) THEN
        RAISE EXCEPTION 'RLS not enabled on learner_error_events';
    END IF;
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.learner_confusion_pairs'::regclass) THEN
        RAISE EXCEPTION 'RLS not enabled on learner_confusion_pairs';
    END IF;
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.learner_remediation_history'::regclass) THEN
        RAISE EXCEPTION 'RLS not enabled on learner_remediation_history';
    END IF;
END $$;
