-- 011. profiles.preferences
--   User preferences (country, interface/explanation language, English variant, time
--   zone and its mode, time/date format, week start, appearance, difficulty, learning
--   goals, notification choices). Validated by backend/preferences.py.
--   Additive and idempotent: one column with a default, so every existing profile is
--   valid immediately. No data is changed or removed. The daily goal stays in
--   profiles.daily_minutes (not duplicated here).
--
--   Run once in the Supabase SQL Editor BEFORE deploying the API that serves
--   /api/preferences. The table already has RLS enabled (service_role only).

ALTER TABLE public.profiles
    ADD COLUMN IF NOT EXISTS preferences JSONB NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN public.profiles.preferences IS
    'User preferences (backend/preferences.py). No secrets. Learning days use preferences.timezone per timezone_mode.';
