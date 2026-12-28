-- Functional verification for proposed Migration 039 (Personal Vocabulary Ecosystem).
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'personal_vocab_entries',
        'personal_collections',
        'personal_collection_items',
        'personal_tags',
        'personal_entry_tags',
        'personal_import_jobs'
    ] LOOP
        IF to_regclass('public.' || t) IS NULL THEN
            RAISE EXCEPTION 'Missing table public.%', t;
        END IF;
        IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass) THEN
            RAISE EXCEPTION 'RLS not enabled on public.%', t;
        END IF;
        IF has_table_privilege('anon', 'public.' || t, 'SELECT')
           OR has_table_privilege('authenticated', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION 'anon/authenticated must not have SELECT on public.%', t;
        END IF;
        IF NOT has_table_privilege('service_role', 'public.' || t, 'SELECT') THEN
            RAISE EXCEPTION 'service_role missing SELECT on public.%', t;
        END IF;
    END LOOP;
END $$;
