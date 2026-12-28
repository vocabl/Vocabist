-- Rollback for proposed migration 037: Vocabist Games & Interactive Learning Ecosystem.
DROP TABLE IF EXISTS public.game_daily_challenges;
DROP TABLE IF EXISTS public.game_attempts;
DROP TABLE IF EXISTS public.game_sessions;
