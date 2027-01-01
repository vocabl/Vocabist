-- Migration 042 (proposed): Expand game_id CHECK constraints for Rapid Fire, Guess the Image, and Daily Treasure Hunt.
-- Additive, idempotent. Does NOT modify Migrations 037 or 041 retrospectively.
-- Does NOT modify public.increment_user_xp (owner-only RPC noted in Migration 031).
-- Note: public.game_attempts inherits game_id via session_id FK to public.game_sessions (no game_id column on game_attempts).

DO $$
DECLARE
    c text;
BEGIN
    IF to_regclass('public.game_sessions') IS NOT NULL THEN
        SELECT conname INTO c FROM pg_constraint
        WHERE conrelid = 'public.game_sessions'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%game_id%speed_blitz%'
        LIMIT 1;
        IF c IS NOT NULL THEN
            EXECUTE format('ALTER TABLE public.game_sessions DROP CONSTRAINT %I', c);
        END IF;
        ALTER TABLE public.game_sessions DROP CONSTRAINT IF EXISTS game_sessions_game_id_check;
        ALTER TABLE public.game_sessions
            ADD CONSTRAINT game_sessions_game_id_check CHECK (game_id IN (
                'match_cards', 'memory_cards', 'speed_blitz',
                'word_builder', 'crossword', 'gravity_challenge',
                'rapid_fire', 'guess_the_image', 'daily_treasure_hunt'
            ));
    END IF;

    IF to_regclass('public.social_challenges') IS NOT NULL THEN
        c := NULL;
        SELECT conname INTO c FROM pg_constraint
        WHERE conrelid = 'public.social_challenges'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%game_id%speed_blitz%'
        LIMIT 1;
        IF c IS NOT NULL THEN
            EXECUTE format('ALTER TABLE public.social_challenges DROP CONSTRAINT %I', c);
        END IF;
        ALTER TABLE public.social_challenges DROP CONSTRAINT IF EXISTS social_challenges_game_id_check;
        ALTER TABLE public.social_challenges
            ADD CONSTRAINT social_challenges_game_id_check CHECK (game_id IN (
                'match_cards', 'memory_cards', 'speed_blitz',
                'word_builder', 'crossword', 'gravity_challenge',
                'rapid_fire', 'guess_the_image', 'daily_treasure_hunt'
            ));
    END IF;

    IF to_regclass('public.game_daily_challenges') IS NOT NULL THEN
        c := NULL;
        SELECT conname INTO c FROM pg_constraint
        WHERE conrelid = 'public.game_daily_challenges'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%game_id%speed_blitz%'
        LIMIT 1;
        IF c IS NOT NULL THEN
            EXECUTE format('ALTER TABLE public.game_daily_challenges DROP CONSTRAINT %I', c);
        END IF;
        ALTER TABLE public.game_daily_challenges DROP CONSTRAINT IF EXISTS game_daily_challenges_game_id_check;
        ALTER TABLE public.game_daily_challenges
            ADD CONSTRAINT game_daily_challenges_game_id_check CHECK (game_id IN (
                'match_cards', 'memory_cards', 'speed_blitz',
                'word_builder', 'crossword', 'gravity_challenge',
                'rapid_fire', 'guess_the_image', 'daily_treasure_hunt'
            ));
    END IF;
END $$;
