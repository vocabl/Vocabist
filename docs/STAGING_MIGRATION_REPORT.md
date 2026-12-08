# Staging migration report

**Status: stopped at step 1 (target identification). No database was contacted and nothing
was changed.** This follows the brief's first stop condition: the target project could not be
verified.

- Repository: `main` at `f392cb9` (docs); latest application code `03dac05`.
- Date: 2026-12-08.

## 1. Target project identity: could not be established

| Check | Result |
|---|---|
| Supabase CLI | not installed in this environment |
| Supabase CLI project link (`supabase/config.toml`, `.temp/project-ref`) | none. The repository has no `supabase/` directory, and nothing was found on disk |
| Database connection settings (`SUPABASE_DB_URL`, `DATABASE_URL`, `SUPABASE_URL`, service-role key) | none in the environment. Only `backend/.env.example` (placeholders) exists |
| `psql` / `pg_dump` | not installed |
| Network | this sandbox has no outbound internet. Requests to `api.supabase.com` and `vocabist-api-staging.onrender.com` both failed to connect (curl status 000) |
| GitHub Actions secrets | none is used for a database by any workflow, and the secrets list is not readable with this token (HTTP 403) |

The repository records the staging service only by name and region (`render.yaml`:
`vocabist-api-staging`, region `singapore`, `DB_BACKEND=supabase`). The Supabase project's
ref, URL and credentials live only in the Render Dashboard (`sync: false`).

The repository also does not establish that this database is separate from production. The
app's release builds call `https://vocabist-api-staging.onrender.com`, and
`frontend/src/startup/startup.ts` calls it "the one authoritative production API address".
So the "staging" database may be the live database real learners use. That alone is a stop
condition until you confirm which project it is.

## 2. Backup

Not attempted: there is no access to the project. Nothing was migrated, so no backup was
needed for this run.

## 3. Migration audit (repository side, done)

There are 25 migration files: `000_consolidated_migration.sql` (historical) and `001`–`024`.
The ones in scope:

| File | Depends on | Notes |
|---|---|---|
| `010_password_reset_tokens.sql` | 003 | additive |
| `011_profile_preferences.sql` | 003 | adds `profiles.preferences`. **Needed by the preferences API** |
| `012_atomic_new_word_allowance.sql` | 004, 006, 011 | guarded |
| `013_atomic_answers_xp_and_daily_plans.sql` | 012 | guarded; stops if existing daily plans collide |
| `014_atomic_session_completion.sql` | 003, 004, 006 | |
| `015_universal_learning_continuity.sql` | 003, 013, 014 | guarded |
| `016_entitlement_security.sql` | 003 | |
| `017_fsrs_review_state.sql` | 004, 006, 012, 013, 015 | guarded; backfills FSRS columns, keeping every due date |
| `018_vocabulary_content_enrichment.sql` | 002 | |
| `019_rls_baseline.sql` | 001–018 | skips missing tables |
| `020_hash_session_tokens.sql` | 003 (019 recommended) | **run only after the new API is live** (below) |
| `021_content_model_and_reading.sql` | 001, 002, 018 | guarded |
| `022_learning_paths_and_scenarios.sql` | 003, 018 | |
| `023_expressions_and_comparisons.sql` | 002, 018, 022 | guarded |
| `024_content_prereviews.sql` | 018 | guarded |

**Migration history.** These migrations have always been applied by hand (Supabase SQL editor
or `psql`). There is no reliable history table, so status has to be read from the schema
itself.

`backend/migrations/staging_audit.sql` (new) does this:

- It checks for the objects each migration creates (23 markers for 010–024).
- It counts raw versus hashed session tokens (020).
- It lists RLS per table, client-role grants and SECURITY DEFINER functions.
- It reports the hand-made RPC `find_words_with_relation_headword` and whether a Supabase
  CLI history table exists.

It runs inside `BEGIN READ ONLY … ROLLBACK`, so it cannot change anything. CI runs it against
a fully migrated database and requires all 23 markers to be present.

**Safety.** In CI, every migration from 012 on is applied twice, each in one transaction, and
the PostgreSQL job runs on every backend change. Guards stop 013, 015 and 017 from running
out of order. None of 010–019 or 021–024 drops or rewrites learner data. 020 rewrites session
tokens and is covered below.

**PostgREST reload.** After DDL, Supabase's PostgREST normally reloads its schema cache by
itself (event trigger). If the API reports `PGRST202` or `PGRST205` (function or table not in
the schema cache) after a migration, run `NOTIFY pgrst, 'reload schema';` once.

## 4. Migrations applied

**None.** Already present: unknown until the audit script is run against the project.

## 5. Migration 020

**Not applied, and must not be applied yet.**

020 hashes every remaining raw session token. An API older than the session-hashing release
looks tokens up raw, so after 020 it would sign out everyone whose row was hashed.

Production has not been deployed since `79706a4` (2026-12-06). Session hashing was released
after that, so the deployed API is presumably older and 020 would sign everyone out.

Order:

1. Deploy the API.
2. Check that `GET /api/auth/me` still works for an existing session.
3. Then apply 020.
4. Do not roll the API back past session hashing afterwards.

## 6–7. Schema and RLS verification

Not done against the project. Run the audit script (step 2 below) and keep its output.

## Remaining blockers

1. **A way to reach the database from where the work runs.** Either run the steps below
   yourself, or give this environment network access and a connection string through a
   secret that is never printed or committed.
2. **Confirmation of which Supabase project `vocabist-api-staging` uses, and whether it is
   the database real users use.** Give the project ref or name, not credentials.
3. **A verified backup.**

## Exact next steps (run them yourself)

Run these in a terminal on your machine. Keep the connection string in your shell only.

1. **Identify the project.** In the Render Dashboard → `vocabist-api-staging` → Environment,
   note the host part of `SUPABASE_URL` (`<ref>.supabase.co`). In the Supabase Dashboard,
   confirm that this project is the one you intend to migrate.
2. **Back it up.**
   - With `pg_dump` at the same major version as the server, or newer (Supabase runs PostgreSQL 15 or 17):
     ```bash
     export STAGING_DB_URL='postgresql://postgres.<ref>:<password>@<pooler-host>:5432/postgres'   # session pooler, from Dashboard -> Connect
     pg_dump "$STAGING_DB_URL" -Fc --no-owner -f vocabist-staging-$(date +%Y%m%d-%H%M).dump
     pg_restore --list vocabist-staging-*.dump | head        # proves the file is readable
     ```
   - On a paid plan, also check Dashboard → Database → Backups for today's daily backup.
3. **Audit (read-only):**
   ```bash
   psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql | tee staging-audit-before.txt
   ```
   - In section 1, a migration whose markers are all `t` is already applied; all `f` means it
     is missing.
   - **Mixed results mean partially applied: stop and send the output.**
   - Also stop if section 0 shows a database you did not expect.
4. **Apply only the missing ones, in order, each in one transaction.**
   - The guards refuse a migration whose dependencies are missing.
   - `-1` rolls a failed file back completely.
   ```bash
   for n in 010 011 012 013 014 015 016 017 018 019 021 022 023 024; do
     # skip numbers that step 3 showed as present
     psql "$STAGING_DB_URL" -1 -X -v ON_ERROR_STOP=1 -f backend/migrations/${n}_*.sql || break
   done
   psql "$STAGING_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql | tee staging-audit-after.txt
   ```
   Every migration is written to be idempotent and was run twice in CI. Still, apply only the
   missing ones.
5. **Deploy the API.** In Render, use "Manual Deploy" → "Deploy latest commit". `main`
   commits carry `[skip render]`, so nothing deploys automatically.
6. **Check the deployed API:**
   - `GET /readyz` returns 200.
   - An existing user can still open the app.
   - Preferences → change "Time format" saves with no "Not saved" notice.
7. **Only then apply 020:**
   ```bash
   psql "$STAGING_DB_URL" -1 -X -v ON_ERROR_STOP=1 -f backend/migrations/020_hash_session_tokens.sql
   ```
   Re-run the audit; section 2 should show `raw = 0`.
8. **Optional:** `python backend/tools/correct_phase6_provenance.py`, as a dry run first (see
   `PHASE_7_1_COMPLETION_REPORT.md`).
9. `unset STAGING_DB_URL`. Keep the dump file somewhere safe, not in the repository.

Waiting for your next instruction. Nothing has been deployed or migrated.
