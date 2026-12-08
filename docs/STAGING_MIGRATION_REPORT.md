# Staging migration report

**Status: no migration has been applied. No database was contacted and nothing was
changed.** This is still true after the reconciliation work of 2026-12-08 (second update,
below).

- Repository: `main`. Deployed code: `f392cb9` (application code `03dac05`).
- Audit tooling: `4041d12`, `90448cc`, `0d47fc1`, `1c90300`.

## Update 2 (2026-12-08): corrected evidence and the reconciliation audit

**Correction.** The first version of this report said "Production has not been deployed
since `79706a4`". That was wrong. It was inferred from commits carrying `[skip render]`,
not observed. Your Render evidence shows that **`f392cb9` was deployed on 2026-12-08**, by
a manual deploy. Two things follow:

1. **The deployed API already includes session hashing.** `backend/session_tokens.py`
   accepts a raw token once and rewrites the row as `h1:` + SHA-256. Migration 020 is
   therefore no longer blocked by the API version. It still waits until migrations
   010–019 and 021–024 are applied and `GET /api/auth/me` has been checked with an existing
   session (runbook stage 7).
2. **The deployed API needs migrations 011–024 and has no fallback when they are missing.**
   `SupabaseRepository` switches on `ATOMIC_*`, `REVIEW_QUEUE_SQL`, `SCENARIOS_SQL`,
   `COMPARISONS_SQL`, `CONTENT_AUDIT_SQL`, `LEARNING_PATHS_SQL` and `CONTENT_PREREVIEW_SQL`
   unconditionally.
   - Your screenshots suggest the database is at roughly the 001–009 state.
   - If that is right, practice answers, session completion, daily plans, Smart Review,
     preferences ("Couldn't save") and the content admin features fail with 5xx errors on
     the live service now.
   - `/readyz` stays 200, because it only counts `topics`.
   - Details:
     `docs/SUPABASE_EXISTING_DATABASE_RECONCILIATION.md`, "Urgent".

**Other facts you provided:**

- The Supabase project is labelled **PRODUCTION**, and it is the project that
  `vocabist-api-staging` uses.
- The Dashboard shows no migration history: `supabase_migrations.schema_migrations` does
  not exist. This is expected, because the migrations were applied in the SQL editor
  (reconciliation §E).
- The Dashboard shows **no backups**.

**What was added:**

- **`backend/migrations/staging_audit.sql`, rewritten.** It is still strictly read-only and
  now fingerprints definitions, not only names. It inventories schemas, extensions, tables
  with row counts, columns, constraints, indexes, functions, triggers, policies, grants,
  storage, auth and migration-history tables. It also runs the 013/014 data pre-checks.
- **`backend/tools/classify_migrations.py`.** It classifies 001–024 as A (fully applied),
  B (partial), C (not applied), D (conflicting) or E (not determinable), checks
  dependencies, and prints an apply order or a stop reason.
- **`backend/migrations/run_staging_audit.ps1`.** The Windows runner. Secrets come only from
  environment variables or a hidden prompt. The session is read-only, and output is written
  outside the repository.
- **CI** (`backend-auth-tests.yml`, jobs `postgres` and `powershell-5-1`). The audit runs on
  real PostgreSQL 16:
  - fully migrated: all A;
  - stopped at 015: 016–024 C, and applying the plan gives all A;
  - deliberately altered: D, D, B and a refused plan;
  - duplicate daily plans: the plan stops before 013, and 013 indeed refuses.

  CI also checks that the `pg_dump` output is identical before and after the audit, and that the PowerShell runner works in PowerShell 7 and parses in Windows
  PowerShell 5.1.

**Classification of the live database: E (not determinable) for every migration.** The
audit has not been run against it, and this environment cannot reach it. The screenshot
hints are recorded in the reconciliation document and are not a classification.

**Next:** `docs/DATABASE_MIGRATION_RUNBOOK.md`. The runbook has ten stages, with an
authorization gate before every connection, write and new resource. It starts with
stage 1 (Render Events, endpoint probes, the in-app check) and stage 2 (the read-only
audit).

Related documents:

- `docs/SUPABASE_BACKUP_AND_RECOVERY.md`: no backup exists, how to take one and prove it
  restores.
- `docs/STAGING_ENVIRONMENT_SEPARATION.md`: the "staging" service is production. Also
  covers how to create a real staging, and the environment variable inventory.

## Update 1 (first run): stopped at step 1, target identity

The checks below still stand.

| Check | Result |
|---|---|
| Supabase CLI | not installed in this environment |
| Supabase CLI project link (`supabase/config.toml`, `.temp/project-ref`) | none |
| Database connection settings | none in the environment; only `backend/.env.example` (placeholders) |
| `psql` / `pg_dump` | not installed |
| Network | no outbound internet; `api.supabase.com` and `vocabist-api-staging.onrender.com` unreachable (curl status 000) |
| GitHub Actions secrets | none is used for a database by any workflow |

The repository records the service only by name and region (`render.yaml`:
`vocabist-api-staging`, `singapore`, `DB_BACKEND=supabase`). The project's ref, URL and key
live only in the Render Dashboard (`sync: false`).

## Migrations in scope

| File | Depends on | Notes |
|---|---|---|
| `010_password_reset_tokens.sql` | 003 | additive |
| `011_profile_preferences.sql` | 003 | adds `profiles.preferences`. **Needed by the preferences API** |
| `012_atomic_new_word_allowance.sql` | 004, 006, 011 | guarded; backfills only NULL `first_learning_day` |
| `013_atomic_answers_xp_and_daily_plans.sql` | 012 | guarded; **stops if existing daily plans collide** (the audit's section 5b shows the count) |
| `014_atomic_session_completion.sql` | 003, 004, 006 | stops if stored completion results collide (section 5b) |
| `015_universal_learning_continuity.sql` | 003, 013, 014 | guarded |
| `016_entitlement_security.sql` | 003 | |
| `017_fsrs_review_state.sql` | 004, 006, 012, 013, 015 | guarded; backfills FSRS columns, keeping every due date |
| `018_vocabulary_content_enrichment.sql` | 002 | |
| `019_rls_baseline.sql` | 001–018 | skips missing tables |
| `020_hash_session_tokens.sql` | 003 (019 recommended) | **irreversible; runbook stage 7 only** |
| `021_content_model_and_reading.sql` | 001, 002, 018 | guarded |
| `022_learning_paths_and_scenarios.sql` | 003, 018 | guarded |
| `023_expressions_and_comparisons.sql` | 002, 018, 022 | guarded |
| `024_content_prereviews.sql` | 018 | guarded |

**PostgREST reload.** After DDL, Supabase's PostgREST normally reloads its schema cache by
itself. If the API still reports `PGRST202`, `PGRST204` or `PGRST205`, run
`NOTIFY pgrst, 'reload schema';` once (runbook stage 5 does this).

## Migrations applied

**None.**
