# Runbook — Proposed Migration 042 (`042_games_expansion.sql`)

> **Status:** Proposed — **NOT applied to production-connected Supabase.**
> The Render service `vocabist-api-staging` connects to production Supabase; treat it as production.

## Purpose

Expands the `game_id` `CHECK` constraint from the original 6 game modes to all 9 supported game modes on:

- `public.game_sessions`
- `public.social_challenges`
- `public.game_daily_challenges`

Added values: `rapid_fire`, `guess_the_image`, `daily_treasure_hunt`.

Note: `public.game_attempts` inherits `game_id` through the `session_id` FK to `public.game_sessions` and has no standalone `game_id` column.

This migration is additive and idempotent. It does **not** alter `public.increment_user_xp`, XP rules (`+10` correct / `+2` incorrect), FSRS-6 scheduling, or historical rows.

## Pre-Migration Checks

1. Take a database backup / verify Supabase point-in-time recovery snapshot is current.
2. Inspect existing `game_id` values across all three tables to ensure no unexpected values exist:

```sql
SELECT 'game_sessions' AS tbl, game_id, count(*) FROM public.game_sessions GROUP BY 2
UNION ALL
SELECT 'social_challenges', game_id, count(*) FROM public.social_challenges GROUP BY 2
UNION ALL
SELECT 'game_daily_challenges', game_id, count(*) FROM public.game_daily_challenges GROUP BY 2
ORDER BY 1, 2;
```

3. Inspect existing `CHECK` constraints:

```sql
SELECT conrelid::regclass AS table_name, conname, pg_get_constraintdef(oid) AS def
FROM pg_constraint
WHERE conrelid IN (
  'public.game_sessions'::regclass,
  'public.social_challenges'::regclass,
  'public.game_daily_challenges'::regclass
)
AND contype = 'c';
```

## Application Procedure (Requires Explicit Owner Approval)

Execute `backend/migrations/proposed/042_games_expansion.sql` in a single transaction on the approved target database:

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f backend/migrations/proposed/042_games_expansion.sql
```

## Post-Migration Verification

1. Confirm all three constraints accept all 9 game IDs and reject invalid IDs:

```sql
SELECT conrelid::regclass AS table_name, conname, pg_get_constraintdef(oid) AS def
FROM pg_constraint
WHERE conrelid IN (
  'public.game_sessions'::regclass,
  'public.social_challenges'::regclass,
  'public.game_daily_challenges'::regclass
)
AND contype = 'c'
ORDER BY 1, 2;
```

2. Smoke-test Daily Treasure Hunt creation & retrieval via authenticated API:
   - `POST /api/games/sessions` with `{"game_id": "daily_treasure_hunt", "mode": "daily"}`
   - Confirm deterministic `daily_key_utc` and `reset_at_utc` fields.
   - Confirm re-opening the same day returns the same challenge words.
   - Submit an answer and confirm idempotent replay returns the same result without duplicate rewards.
   - Confirm `xp_awarded` remains `0` (deferred owner RPC; FSRS-6 untouched).

## Rollback Plan

> **Important:** Before rolling back, confirm no rows in `game_sessions`, `social_challenges`, or `game_daily_challenges` contain `rapid_fire`, `guess_the_image`, or `daily_treasure_hunt` (otherwise the narrower 6-value `CHECK` constraint will fail loudly to prevent silent data corruption).

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f backend/migrations/proposed/042_games_expansion_rollback.sql
```
