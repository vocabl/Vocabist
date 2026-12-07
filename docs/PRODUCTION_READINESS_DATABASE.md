# Database readiness: migrations 010-019

Status at commit `7fa8a60` (main). **No migration has been applied to production
Supabase by this work.** Everything below was applied only to throwaway PostgreSQL 16
databases (`pgvector/pgvector:pg16`) in GitHub Actions.

## Order and dependencies

| # | File | Adds | Requires | Guarded |
|---|---|---|---|---|
| 010 | `010_password_reset_tokens.sql` | `password_reset_tokens` (RLS, no client grants) | 003 | - |
| 011 | `011_profile_preferences.sql` | `profiles.preferences` JSONB | 003 | - |
| 012 | `012_atomic_new_word_allowance.sql` | `user_word_progress.first_learning_day` + backfill, `start_new_word` | 004, 006, 011 | - |
| 013 | `013_atomic_answers_xp_and_daily_plans.sql` | unique answer-attempt and plan indexes, `record_answer`, `get_or_create_daily_plan` | 012 | yes (stops without 012) |
| 014 | `014_atomic_session_completion.sql` | unique completion index, `complete_session` | 003, 004, 006 | - |
| 015 | `015_universal_learning_continuity.sql` | `learning_sessions` (RLS) and 7 functions | 013, 014 | yes |
| 016 | `016_entitlement_security.sql` | entitlement tables (RLS) and 4 functions | 003 | - |
| 017 | `017_fsrs_review_state.sql` | FSRS columns + backfill, due index, `record_answer` (same signature), `review_queue`, `review_counts`, `fsrs_retrievability` | 012, 013, 015 | yes |
| 018 | `018_vocabulary_content_enrichment.sql` | `words.collocations`, `content_audit_log` (RLS), `set_word_status` | 002 | - |
| 019 | `019_rls_baseline.sql` | RLS on every application table; anon/authenticated grants revoked; fixed `search_path` for `set_updated_at` and `learning_session_state` | none (skips missing tables) | - |
| 020 | `020_hash_session_tokens.sql` | hashes remaining raw session tokens | **the API release with `session_tokens.py` must be live first** (`docs/SESSION_TOKEN_SECURITY.md`) | - |

Apply strictly in this order; 010-019 before the API deploy, 020 after it. 013, 015 and 017 now refuse to run (and change
nothing) when an earlier migration is missing: PL/pgSQL bodies are not checked when a
function is created, so before this guard 017 could be applied without 012/013 and fail
only at the first answer.

## Function signatures the API calls

Checked in CI by `tests/test_pg_security_baseline.py::test_every_rpc_the_api_sends_matches_a_database_function`:
every `sb.rpc(...)` in `db/supabase_repo.py` is driven through a recording client and the
function name and argument names are compared with `pg_proc` (17 functions).

| Function | Signature | Migration |
|---|---|---|
| `start_new_word` | `(text, text, date, integer, jsonb, jsonb, text)` | 012 |
| `record_answer` | `(text, text, text, date, integer, integer, jsonb, jsonb, integer, boolean)` | 013, replaced by 017 |
| `get_or_create_daily_plan` | `(text, date, jsonb)` | 013 |
| `complete_session` | `(text, text, date, boolean, integer, integer, integer, text, jsonb)` | 014 |
| `create_learning_session` | `(text, text, text, text, text, text, date, date, text, jsonb)` | 015 |
| `record_session_answer` | `(text, text, integer, text, text, date, integer, integer, jsonb, jsonb, integer, boolean)` | 015 |
| `skip_session_item` | `(text, text, integer)` | 015 |
| `abandon_learning_session` | `(text, text, integer)` | 015 |
| `complete_learning_session` | `(text, text, date, boolean, integer, integer, integer, text, jsonb)` | 015 |
| `touch_learning_session` | `(text, text)` | 015 |
| `review_queue` | `(text, timestamptz, integer, integer, integer)` | 017 |
| `review_counts` | `(text, timestamptz, integer)` | 017 |
| `set_word_status` | `(text, text, text, text, jsonb, text)` | 018 |
| `match_word_embeddings`, entitlement functions | see 009 / 016 | |

All are `SECURITY INVOKER` with a fixed `search_path`; writes take a row lock or an
advisory lock and a `lock_timeout` of 5 s. EXECUTE is revoked from PUBLIC, `anon` and
`authenticated` and granted to `service_role` only.

## Findings fixed in this review

| Finding | Severity | Fix |
|---|---|---|
| RLS for the tables of 001-008 (`users`, `user_sessions` with bearer tokens, `profiles`, progress, analytics, ...) existed only in the Python script `migrations/enable_rls.py`. A database built from the SQL files alone exposed them to Supabase's `anon` / `authenticated` API roles | High (fresh installs; production depends on whether the script was run) | `019_rls_baseline.sql` enables RLS on all 23 tables and revokes client-role table, sequence and function privileges |
| 013/015/017 could be applied out of order | Medium | dependency guards (above) |
| 017 backfilled `first_mastered_at` from `updated_at`, which 007's trigger rewrites on every UPDATE (012's backfill included), so mastery dates could become the migration time | Low | `last_reviewed_at` first |
| 018 `set_word_status` reported a missing word as changed (found earlier by its test) | Medium | fixed before this review |
| 016 refresh used the transaction start time and could ignore a concurrent grant (found earlier by its test) | Medium | fixed before this review |

Not changed: legacy `000_consolidated_migration.sql` (historical; not part of the
order), the existing partial index `uwp_review_queue_idx` (still used by older code).

## Test evidence (GitHub Actions, job `postgres`, run `47695180446`)

The job reproduces Supabase's defaults first: roles `anon`, `authenticated`,
`service_role` (BYPASSRLS) and `ALTER DEFAULT PRIVILEGES` granting client roles ALL on
new tables and EXECUTE on new functions, so the permission checks cannot pass only
because CI is stricter than Supabase.

| Check | Result |
|---|---|
| Fresh install 001-011, then 012-019 in order | pass |
| Upgrade from representative pre-012 data (`tests/pg_legacy_fixture.py`: legacy free and legacy Pro users, a session token, MASTERED/LEARNING/RECALLING/SEEN rows, a row without due date, answer events, a study session) | pass: every row survives; 012 learning day backfilled in the student's zone (Berlin); 017 stability/difficulty/skills from the old interval and answer events; due dates unchanged; legacy Pro stays Pro with no grant; an upgraded row accepts an answer once (+10 XP once) (`tests/test_pg_upgrade_path.py`, 6 tests) |
| Each of 012-019 applied twice, each run in one transaction (`psql -1`) | pass (idempotent, transaction-safe) |
| Out-of-order: 013, 015, 017 on a 001-011 database | all refused with their guard message; the refused 017 left no `srs_*` column |
| Permissions: every table RLS on, no client-role privilege; no function executable by client roles | pass (`tests/test_pg_security_baseline.py`) |
| Concurrency, duplicates, rollback | existing suites: 20 concurrent new words, concurrent same-attempt answers, two processes, two API instances, injected failures and lost connections roll back (012-018 test files) |
| Total | 105 PostgreSQL tests + 2 timing tests passed |

What this does **not** prove: behaviour of the real Supabase project (its existing
data, extensions schema, PostgREST version, pooler), and whether `enable_rls.py` was
ever run on production.

## Manual production application (you)

Prerequisites: a database backup or point-in-time-recovery window; the SQL editor of
the production project; no API deploy in progress.

1. Check what is already applied:

   ```sql
   SELECT p.proname, pg_get_function_identity_arguments(p.oid)
   FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
   WHERE n.nspname = 'public' AND p.proname IN ('start_new_word','record_answer','get_or_create_daily_plan',
     'complete_session','create_learning_session','record_session_answer','review_queue','set_word_status',
     'admin_grant_entitlement') ORDER BY 1;
   SELECT column_name FROM information_schema.columns
   WHERE table_name = 'user_word_progress' AND column_name IN ('first_learning_day','srs_stability');
   SELECT relname, relrowsecurity FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' ORDER BY 1;
   ```

2. Run each missing file from 010 to 019 in order, one file per SQL-editor run, and stop
   at the first error. Every file is idempotent and was tested both as a single
   transaction and run twice, so after fixing the cause the same file can simply be run
   again. With direct database access, `psql "$DB_URL" -1 -v ON_ERROR_STOP=1 -f <file>`
   applies a file atomically (what CI does).
3. Refresh the PostgREST schema cache (Supabase usually does this automatically after
   DDL; run it anyway so new functions are callable at once):

   ```sql
   NOTIFY pgrst, 'reload schema';
   ```

4. Verify:

   ```sql
   -- every application table protected (expect no rows)
   SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
     AND NOT c.relrowsecurity
     AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e');
   -- client roles cannot read tokens (expect false, false)
   SELECT has_table_privilege('anon', 'public.user_sessions', 'SELECT'),
          has_table_privilege('authenticated', 'public.user_sessions', 'SELECT');
   -- no API function callable by client roles (expect no rows)
   SELECT p.oid::regprocedure FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace
     AND (has_function_privilege('anon', p.oid, 'EXECUTE') OR has_function_privilege('authenticated', p.oid, 'EXECUTE'))
     AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e');
   -- 017 backfill: nobody reset, nothing newly due (compare with the counts taken in step 1)
   SELECT count(*) FILTER (WHERE scheduler_version = 1) AS backfilled,
          count(*) FILTER (WHERE times_seen > 0 AND srs_stability IS NULL) AS missed,
          count(*) FILTER (WHERE status = 'NEW' AND times_seen > 0) AS reset
   FROM public.user_word_progress;
   -- 016: legacy Pro unchanged (same count as before)
   SELECT count(*) FROM public.users WHERE tier = 'pro' AND pro_until IS NULL;
   ```

   Before step 2, record `SELECT count(*) FROM user_word_progress WHERE next_review_at <= now()`
   and the legacy Pro count; afterwards the due count may grow only by MASTERED words
   (now kept in maintenance review), never by others.

5. Then deploy the API (see `docs/PRODUCTION_RELEASE_CHECKLIST.md`).

## Rollback and recovery

- All migrations are additive. Roll the **API** back first; the new columns, tables and
  functions can stay in place for the older API.
- 017 replaced `record_answer`: if needed, re-run 013's definition of that function only.
- 019: `ALTER TABLE ... DISABLE ROW LEVEL SECURITY` per table restores the old state
  (not advised; the app never uses the client roles).
- Never drop `learning_sessions`, `content_audit_log` or the entitlement tables while an
  API release that uses them runs.
- Data recovery: Supabase backups / point-in-time recovery (plan-dependent).
