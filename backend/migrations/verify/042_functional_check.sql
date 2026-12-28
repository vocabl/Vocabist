-- Functional check for proposed Migration 042 (9-game CHECK constraints).
DO $$
DECLARE
    tbl text;
    def_txt text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['game_sessions', 'social_challenges'] LOOP
        IF to_regclass('public.' || tbl) IS NOT NULL THEN
            SELECT pg_get_constraintdef(oid) INTO def_txt
            FROM pg_constraint
            WHERE conrelid = ('public.' || tbl)::regclass AND contype = 'c'
              AND conname = tbl || '_game_id_check';
            IF def_txt IS NULL OR def_txt NOT LIKE '%rapid_fire%' OR def_txt NOT LIKE '%guess_the_image%' OR def_txt NOT LIKE '%daily_treasure_hunt%' THEN
                RAISE EXCEPTION 'Migration 042 check failed on public.%', tbl;
            END IF;
        END IF;
    END LOOP;
END $$;
