-- Functional verification for proposed migration 037 (Vocabist Games).
DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'game_sessions',
        'game_attempts',
        'game_daily_challenges'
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
END $$;
