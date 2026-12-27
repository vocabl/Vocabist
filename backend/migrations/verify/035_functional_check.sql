-- Functional verification for proposed migration 035.
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'exam_sources',
        'exam_content_items',
        'exam_content_review_audit'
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

    IF has_sequence_privilege('anon', 'public.exam_content_review_audit_id_seq', 'USAGE')
       OR has_sequence_privilege('authenticated', 'public.exam_content_review_audit_id_seq', 'USAGE') THEN
        RAISE EXCEPTION 'anon/authenticated must not have sequence privileges on exam_content_review_audit_id_seq';
    END IF;
END $$;
