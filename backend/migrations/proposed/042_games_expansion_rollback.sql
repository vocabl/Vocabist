-- Rollback for proposed Migration 042: restores the game_id CHECK constraints that existed before 042.
--   game_sessions, game_daily_challenges: the 6 original games (Migration 037).
--   social_challenges: all 9 games, exactly as Migration 041 created it (042 did not widen it, so
--   narrowing it here would undo part of 041 and fail on valid 041 rows).
-- Fails with check_violation (23514), changing nothing, while game_sessions or game_daily_challenges
-- still hold rapid_fire / guess_the_image / daily_treasure_hunt rows (see the runbook).
DO $$
BEGIN
    IF to_regclass('public.game_sessions') IS NOT NULL THEN
        ALTER TABLE public.game_sessions DROP CONSTRAINT IF EXISTS game_sessions_game_id_check;
        ALTER TABLE public.game_sessions ADD CONSTRAINT game_sessions_game_id_check CHECK (game_id IN (
            'match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword', 'gravity_challenge'
        ));
    END IF;
    IF to_regclass('public.social_challenges') IS NOT NULL THEN
        ALTER TABLE public.social_challenges DROP CONSTRAINT IF EXISTS social_challenges_game_id_check;
        ALTER TABLE public.social_challenges ADD CONSTRAINT social_challenges_game_id_check CHECK (game_id IN (
            'match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword', 'gravity_challenge',
            'rapid_fire', 'guess_the_image', 'daily_treasure_hunt'
        ));
    END IF;
    IF to_regclass('public.game_daily_challenges') IS NOT NULL THEN
        ALTER TABLE public.game_daily_challenges DROP CONSTRAINT IF EXISTS game_daily_challenges_game_id_check;
        ALTER TABLE public.game_daily_challenges ADD CONSTRAINT game_daily_challenges_game_id_check CHECK (game_id IN (
            'match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword', 'gravity_challenge'
        ));
    END IF;
END $$;
