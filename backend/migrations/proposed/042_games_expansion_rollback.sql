-- Rollback for proposed Migration 042 (restores original 6-game CHECK constraints).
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
            'match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword', 'gravity_challenge'
        ));
    END IF;
    IF to_regclass('public.game_daily_challenges') IS NOT NULL THEN
        ALTER TABLE public.game_daily_challenges DROP CONSTRAINT IF EXISTS game_daily_challenges_game_id_check;
        ALTER TABLE public.game_daily_challenges ADD CONSTRAINT game_daily_challenges_game_id_check CHECK (game_id IN (
            'match_cards', 'memory_cards', 'speed_blitz', 'word_builder', 'crossword', 'gravity_challenge'
        ));
    END IF;
END $$;
