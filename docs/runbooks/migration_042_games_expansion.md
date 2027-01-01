# Runbook — Proposed Migration 042 (`042_games_expansion.sql`)

> **Status:** Proposed — **NOT applied to production-connected Supabase.**
> The Render service `vocabist-api-staging` connects to production Supabase; treat it as production.
> Applying it needs explicit owner approval. A green CI run is not that approval.

## Purpose

Expands the `game_id` `CHECK` constraint from the original 6 game modes to all 9 supported game modes on:

| Table | Before 042 | After 042 | Rollback restores |
|---|---|---|---|
| `public.game_sessions` | 6 games (037) | 9 games | 6 games |
| `public.game_daily_challenges` | 6 games (037) | 9 games | 6 games |
| `public.social_challenges` | 9 games (041 already lists all nine) | 9 games (re-created, same list) | 9 games (the 041 definition) |

Added values: `rapid_fire`, `guess_the_image`, `daily_treasure_hunt`.

Note: `public.game_attempts` inherits `game_id` through the `session_id` FK to `public.game_sessions` and has no standalone `game_id` column.

This migration changes constraints only. It does **not** alter `public.increment_user_xp`, XP rules (`+10` correct / `+2` incorrect), FSRS-6 scheduling, or any row.

**Why it matters today:** until 042 is applied, `POST /api/games/sessions` for Rapid Fire, Guess the Image or Daily Treasure Hunt on Supabase fails at the insert (`23514 check_violation`) and the API answers `503 Could not persist new game session.` The other six games are unaffected.

## Review notes (2027-01-01)

- Forward SQL: every legacy `game_id` CHECK on each table is dropped in a loop (the first version dropped only the first match, so a second, differently named 6-game CHECK would have stayed and kept rejecting the new games), then `<table>_game_id_check` is re-created with nine values. Idempotent: a second run gives the same result.
- Rollback SQL: fixed so `social_challenges` goes back to its 041 definition (nine games). The first version narrowed it to six, which undid part of 041 and failed on valid 041 rows.
- `verify/042_functional_check.sql`: now covers all three tables, all nine values, and fails when more than one `game_id` CHECK remains on a table.
- Locking: `ADD CONSTRAINT ... CHECK` takes an `ACCESS EXCLUSIVE` lock on each table while it scans the existing rows. Game tables are small, so this is expected to take well under a second, but game requests wait for it. Apply in a quiet period.
- Executed against a disposable local PostgreSQL (PGlite, PostgreSQL 19 in WASM; not Supabase, not production) after 037 + 038 and a `social_challenges` table with the 041 CHECK. The results are in `verification/migration042/`.

## 1. Pre-migration checklist

- [ ] Owner approval recorded (who, when, which database).
- [ ] Target confirmed: the production Supabase project (the one `vocabist-api-staging` uses). Compare the project ref hash with the backup workflow's `expected_project_sha256` input.
- [ ] Migrations 037, 038 (and 041 if social features are live) already applied: run `prod-db-031-044.yml` with `stage=precheck` (read-only) and read its report.
- [ ] Fresh backup taken (section 2) and its run id written down.
- [ ] Read-only pre-checks (section 3) run and saved.
- [ ] No deploy in progress; a quiet period chosen.

## 2. Backup plan

1. Run **Production full database backup** (`.github/workflows/prod-full-db-backup.yml`, manual, read-only, protected by the `vocabist-production-db` environment) from `main` with `confirm = create-full-db-backup` and, if known, `expected_project_sha256`.
2. The workflow dumps the whole `public` schema with `pg_dump --format=custom`, restores it into a disposable PostgreSQL 17 service, verifies every table's row count and the XP sums, then encrypts it (AES-256). Keep the run id and the `SHA256SUMS` artifact.
3. Also confirm that Supabase point-in-time recovery is enabled for the project (dashboard → Database → Backups).
4. Save the output of the section 3 queries next to the backup: the rollback needs the exact pre-042 constraint definitions.

## 3. Read-only pre-checks

```sql
-- existing game_id values per table (expect only the six original games in game_sessions / game_daily_challenges)
SELECT 'game_sessions' AS tbl, game_id, count(*) FROM public.game_sessions GROUP BY 2
UNION ALL
SELECT 'social_challenges', game_id, count(*) FROM public.social_challenges GROUP BY 2
UNION ALL
SELECT 'game_daily_challenges', game_id, count(*) FROM public.game_daily_challenges GROUP BY 2
ORDER BY 1, 2;

-- every game_id CHECK now in place (expect exactly one per table)
SELECT conrelid::regclass AS table_name, conname, pg_get_constraintdef(oid) AS def
FROM pg_constraint
WHERE conrelid IN ('public.game_sessions'::regclass, 'public.social_challenges'::regclass,
                   'public.game_daily_challenges'::regclass)
  AND contype = 'c' AND pg_get_constraintdef(oid) ILIKE '%game_id%'
ORDER BY 1, 2;

-- XP baseline (must be identical after the migration)
SELECT (SELECT count(*) FROM public.users) AS users_rows, (SELECT coalesce(sum(xp), 0) FROM public.users) AS users_xp,
       (SELECT count(*) FROM public.profiles) AS profiles_rows, (SELECT coalesce(sum(xp), 0) FROM public.profiles) AS profiles_xp;
```

If `social_challenges` does not exist, 041 is not applied; 042 skips that table.

## 4. Apply (requires explicit owner approval)

Preferred: `prod-db-031-044.yml` with `stage = apply-031-042` and `confirm = apply-031-042`. It applies only the remaining 031..042 migrations in order, runs each `verify/*_functional_check.sql`, refuses to run unless 043/044 are live, and fails if the XP baseline changes.

Manual alternative (same SQL, one transaction):

```bash
psql "$DATABASE_URL" -X -v ON_ERROR_STOP=1 -1 -f backend/migrations/proposed/042_games_expansion.sql
psql "$DATABASE_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/verify/042_functional_check.sql
```

Forward SQL: `backend/migrations/proposed/042_games_expansion.sql` (exact file; do not paste edited copies).

## 5. Post-migration verification

1. `verify/042_functional_check.sql` passes (it raises an exception otherwise).
2. The section 3 constraint query shows exactly one `game_id` CHECK per table, each listing nine games.
3. The XP baseline query returns the same four numbers as before.
4. Behaviour, inside a transaction that is rolled back (nothing is kept):

```sql
BEGIN;
-- pick a real user id for the test; the row disappears on ROLLBACK
INSERT INTO public.game_sessions (id, user_id, game_id) VALUES ('m042-check', '<user_id>', 'daily_treasure_hunt');
SAVEPOINT s;
INSERT INTO public.game_sessions (id, user_id, game_id) VALUES ('m042-bad', '<user_id>', 'not_a_game');  -- must fail: 23514
ROLLBACK;
```

5. App smoke test with a test account (authenticated API):
   - `POST /api/games/sessions` with `{"game_id": "daily_treasure_hunt", "mode": "daily"}` returns 200, not 503.
   - The response has `daily_key_utc` and `reset_at_utc`; reopening on the same UTC day returns the same words.
   - Submitting the same answer twice returns the same result without a duplicate reward.
   - `xp_awarded` stays `0` (games XP is deferred to an owner RPC; FSRS-6 untouched).
   - Start one Rapid Fire and one Guess the Image session; both return 200.

## 6. Rollback plan

Rollback SQL: `backend/migrations/proposed/042_games_expansion_rollback.sql`. It restores the 6-game CHECK on `game_sessions` and `game_daily_challenges` and the 9-game 041 CHECK on `social_challenges`.

1. Rollback is only possible while no `game_sessions` / `game_daily_challenges` row uses a new game. Check:

```sql
SELECT 'game_sessions' AS tbl, count(*) FROM public.game_sessions
 WHERE game_id IN ('rapid_fire', 'guess_the_image', 'daily_treasure_hunt')
UNION ALL
SELECT 'game_daily_challenges', count(*) FROM public.game_daily_challenges
 WHERE game_id IN ('rapid_fire', 'guess_the_image', 'daily_treasure_hunt');
```

   If either count is above zero, the rollback fails with `23514` and changes nothing (tested). Do not delete learner rows to force it; keep 042 in place and fix forward instead.
2. Run it in one transaction and re-run the section 3 constraint query:

```bash
psql "$DATABASE_URL" -X -v ON_ERROR_STOP=1 -1 -f backend/migrations/proposed/042_games_expansion_rollback.sql
```

3. After a rollback, the three new games answer 503 again on Supabase (expected).
