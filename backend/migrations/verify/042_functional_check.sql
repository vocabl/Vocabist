-- Functional check for proposed Migration 042 (9-game CHECK constraints).
-- For each of the three tables (when present): the named constraint lists all nine games, no
-- other game_id CHECK remains (a narrower leftover would still reject the new games).
DO $$
DECLARE
    tbl text;
    def_txt text;
    n_checks int;
    gid text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['game_sessions', 'social_challenges', 'game_daily_challenges'] LOOP
        IF to_regclass('public.' || tbl) IS NOT NULL THEN
            SELECT pg_get_constraintdef(oid) INTO def_txt
            FROM pg_constraint
            WHERE conrelid = ('public.' || tbl)::regclass AND contype = 'c'
              AND conname = tbl || '_game_id_check';
            IF def_txt IS NULL THEN
                RAISE EXCEPTION 'Migration 042 check failed: public.%_game_id_check is missing', tbl;
            END IF;
            FOREACH gid IN ARRAY ARRAY['match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword',
                                       'gravity_challenge', 'rapid_fire', 'guess_the_image', 'daily_treasure_hunt'] LOOP
                IF def_txt NOT LIKE '%''' || gid || '''%' THEN
                    RAISE EXCEPTION 'Migration 042 check failed: public.% does not allow %', tbl, gid;
                END IF;
            END LOOP;
            SELECT count(*) INTO n_checks
            FROM pg_constraint
            WHERE conrelid = ('public.' || tbl)::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) ILIKE '%game_id%';
            IF n_checks <> 1 THEN
                RAISE EXCEPTION 'Migration 042 check failed: public.% has % game_id CHECK constraints (expected 1)', tbl, n_checks;
            END IF;
        END IF;
    END LOOP;
END $$;
