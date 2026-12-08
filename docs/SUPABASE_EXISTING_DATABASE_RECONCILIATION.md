# Supabase existing-database reconciliation

**Status: the live database has not been inspected. All live-state results below are
"not verified".** This environment has no outbound network, no database credentials, and no
`psql`, `pg_dump` or Supabase CLI. Requests to `vocabist-api-staging.onrender.com` and
`api.supabase.com` fail to connect (curl status 000). No database, Render service or Supabase
project was contacted or changed.

What this document does:

- It works out from the repository what the database should contain, migration by
  migration.
- It records what your Dashboard screenshots suggest, and labels those as hints.
- It provides a read-only audit and a classifier that turn one command you run into an
  A–E classification for every migration (sections F and D).

Repository: `main`. The audit tooling landed in `4041d12`, `90448cc`, `0d47fc1` and `1c90300`. The deployed code is
`f392cb9` (documentation only on top of `03dac05`).

## Summary

| Question | Answer | Basis |
|---|---|---|
| Which commit is deployed? | `f392cb9`, deployed 2026-12-08 | your Render evidence (not observable from here) |
| Does the deployed API need migrations 011–024? | **Yes, without fallbacks** | `backend/db/supabase_repo.py` (below) |
| Are 010–024 applied? | **Not verified.** The screenshots suggest none of them | table list hint, section D |
| Is migration history tracked anywhere? | No. Nothing reliable exists | section E |
| Is there a backup? | **No** (Dashboard: "Last backup: No backups") | your screenshot |
| Is staging separate from production? | **No.** Render `vocabist-api-staging` uses the project labelled PRODUCTION, and release builds of the app call that service | your evidence; `frontend/src/startup/startup.ts` |

## Urgent: the deployed API probably fails for learners right now

`f392cb9` runs `SupabaseRepository`. That class switches on every database feature from
migrations 012–024 unconditionally. There is no runtime check for a missing function or
column:

| Flag in `backend/db/supabase_repo.py` | Line | Needs | What fails if it is missing |
|---|---|---|---|
| `CONTENT_AUDIT_SQL = True` | 707 | 018 `set_word_status`, `content_audit_log` | admin publish / status changes |
| `LEARNING_PATHS_SQL = True` | 745 | 022 | learning paths |
| `SCENARIOS_SQL = True` | 788 | 022 (+023 `response_tasks`) | scenarios |
| `COMPARISONS_SQL = True` | 824 | 023 | word comparisons, `entry_type` filters |
| `CONTENT_PREREVIEW_SQL = True` | 860 | 024 | admin pre-review |
| `REVIEW_QUEUE_SQL = True` | 890 | 017 `review_queue`, `review_counts` | Smart Review |
| `ATOMIC_NEW_WORDS = True` | 933 | 012 `start_new_word` | learning a new word |
| `ATOMIC_ANSWERS`, `ATOMIC_PLANS = True` | 948–949 | 013/017 `record_answer`, `get_or_create_daily_plan` | **every practice answer**, the daily plan |
| `ATOMIC_COMPLETION = True` | 968 | 014 `complete_session` | finishing a session (XP, streak) |
| `ATOMIC_SESSIONS = True` | 1002 | 015 `learning_sessions` and its functions | starting or resuming practice |

Without the objects, the calls fail:

- PostgREST answers a missing function with `PGRST202` and a missing column with `PGRST204`.
- The preferences endpoints turn that into HTTP 503 with "Your preferences could not be
  saved right now" (`server.py`, `PREFS_SAVE_FAILED`). `profiles.preferences` comes from
  migration 011.
- The practice routes fail with 5xx errors.

The "Couldn't save" reports fit this explanation. It is a probable cause, not a confirmed
one.

`/readyz` stays green regardless, because it only counts `topics` (`server.py` `readyz`).
A healthy readiness check therefore says nothing about migrations.

**Check now, in the app:**

1. Sign in.
2. Answer one practice question.
3. Change Settings → Time format.

If either fails, the cause is almost certainly missing migrations. Run the audit (section F)
before anything else.

There is no safe "quick fix" from the API side. Rolling the API back to a commit before
these flags would also roll back other features. The rollback target has not been verified
against this database either.

## A. Deployment verification

Not observable from here. Run these yourself.

**bash:**

```bash
B=https://vocabist-api-staging.onrender.com
for p in /healthz /readyz /api/ /api/auth/providers /api/capabilities; do
  printf '%-22s ' "$p"; curl -s -o /dev/null -w '%{http_code}\n' "$B$p"
done
curl -s "$B/readyz"; echo
```

**PowerShell:**

```powershell
$B = 'https://vocabist-api-staging.onrender.com'
foreach ($p in '/healthz','/readyz','/api/','/api/auth/providers','/api/capabilities') {
  try { $r = Invoke-WebRequest -Uri "$B$p" -UseBasicParsing; "{0,-22} {1}" -f $p, $r.StatusCode }
  catch { "{0,-22} {1}" -f $p, [int]$_.Exception.Response.StatusCode }
}
```

| Endpoint | Expected | Meaning |
|---|---|---|
| `/healthz` | 200 `{"status":"ok"}` | process is up. No database call |
| `/readyz` | 200 `{"status":"ok","checks":{"database":true,"nvidia_configured":…}}` | database reachable (`topics` count). **Not a migration check** |
| `/api/` | 200 `{"service":"vocabist","status":"ok"}` | router mounted |
| `/api/auth/providers` | 200 `{"email":true,"google":<bool>}` | `google` is true only if `GOOGLE_OAUTH_CLIENT_IDS` is set |
| `/api/capabilities` | **401 without a token, by design** | `Depends(get_current_user)` (`server.py`). The app calls it after sign-in (`useCapabilities`). With a valid token it returns booleans only |

None of these endpoints reports the commit. The authoritative record is Render Dashboard →
`vocabist-api-staging` → Events: "Deploy live for `f392cb9`". Commits on `main` carry
`[skip render]`, so this deploy was manual.

## B. Project identity

From the repository, only these facts are known:

- The Render service name is `vocabist-api-staging` and its region is `singapore`
  (`render.yaml`).
- `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` are `sync: false`, so their values exist
  only in the Render Dashboard.

From your evidence, the project Render points at is labelled **PRODUCTION**.

To confirm without exposing secrets:

1. Render → `vocabist-api-staging` → Environment. Note only the host of `SUPABASE_URL`, which
   has the form `<ref>.supabase.co`.
2. Supabase → Project Settings → General. The project ID must equal `<ref>`.
3. Run the audit. Section 0 prints the database name, role and server version, and never the
   host or credentials. Section 3 prints exact row counts. Compare them with your figures:
   `analytics_events` about 852, `ai_coach_content` 22, `ai_coach_usage` 22, `articles` 4.
   A large mismatch means a different project.

## C. Inventory

The audit (`backend/migrations/staging_audit.sql`) covers every item the brief asked for:

| Item | Section |
|---|---|
| schemas and table counts | 1 |
| extensions | 2 |
| tables: RLS, forced RLS, exact row counts, sizes | 3 |
| columns: type, NOT NULL, default | 13 (`fp\|column`) |
| primary, foreign, unique and check keys with definitions | 13 (`fp\|constraint`) |
| indexes, uniqueness, definition digest | 13 (`fp\|index`) |
| functions: identity arguments, body digest, SECURITY DEFINER, `search_path`, client EXECUTE | 8, 13 |
| triggers | 9 |
| RLS policies (`public`, `storage`) | 6 |
| table grants to `anon`, `authenticated`, `PUBLIC` | 7, 13 |
| storage buckets (id, name, public, object count) | 10 |
| Supabase Auth user count | 11 |
| migration-history tables | 12 |
| session tokens: raw and hashed counts | 5 |
| data pre-checks of 013 and 014 (existing duplicates they would refuse) | 5b |

**Screenshot hint, not verified.** The table list you showed:

- It runs alphabetically from `ai_coach_content` to `user_word_progress`. Tables that sort
  after that name (`users`, `word_comparisons`, `word_embeddings`, `words`) were probably
  outside the view.
- It contains `embeddings_jobs`. Migration 009 names this table `embedding_jobs`, so check the
  exact name.
- It contains none of `billing_events`, `entitlement_grants`, `entitlement_audit_log` (016),
  `content_audit_log` (018), `content_prereviews` (024), `learning_paths` (022),
  `learning_sessions` (015), `password_reset_tokens` (010) or `scenarios` (022).

All of those sort inside the visible range, so they would have appeared if they existed. That
points to a database at roughly the 001–009 state. The list says nothing about 023
(`word_comparisons` sorts after the visible range) or about the column- and function-only
migrations 011–014, 017, 019–021.

## D. Classification of migrations 010–024

Each migration is classified as one of:

- **A** fully applied
- **B** partially applied
- **C** not applied
- **D** conflicting
- **E** not determinable

The classifier compares definitions, not only names:

- **Columns:** type and NOT NULL.
- **Functions:** MD5 of the body with whitespace runs collapsed. This digest matches what
  PostgreSQL stores in `prosrc`, so a file pasted into the SQL editor still matches. It also
  identifies which migration's version of a replaced function is live (`record_answer` from
  013 or 017, `set_word_status` from 018 or 021).
- **Overloads:** an extra overload counts as a conflict.
- **Indexes:** existence and table.
- **Named constraints:** existence. For 023, the category rule must contain
  `meeting_people`.
- **RLS:** where the migration enables it.
- **019:** RLS on, and no client grants, on every 001–009 table.
- **020:** raw versus hashed session counts.

The expected objects are parsed from the migration files themselves. The tests check the
parser and the dependency map against the headers.

**Current classification: E for every migration, because no audit output exists.** The
right-hand column is only the screenshot hint.

| Migration | Creates (classifier checks) | Depends on | Class | Screenshot hint |
|---|---|---|---|---|
| 010 password reset tokens | table `password_reset_tokens`, 2 indexes, RLS | 003 | **E** | likely C |
| 011 profile preferences | `profiles.preferences jsonb NOT NULL` | 003 | **E** | not visible in a table list |
| 012 atomic new-word allowance | `user_word_progress.first_learning_day`, `start_new_word`, 2 indexes (+ backfill of NULLs only) | 004, 006, 011 | **E** | unknown |
| 013 atomic answers and plans | `record_answer`, `get_or_create_daily_plan`, 2 unique indexes (raises if existing rows collide) | 012 | **E** | unknown |
| 014 atomic session completion | `complete_session`, 2 indexes | 003, 004, 006 | **E** | unknown |
| 015 learning continuity | table `learning_sessions`, 7 functions, 2 indexes, RLS | 003, 013, 014 | **E** | likely C |
| 016 entitlement security | 3 tables, `users.pro_until`, 4 functions, 3 indexes, RLS | 003 | **E** | likely C |
| 017 FSRS review state | 8 `user_word_progress` columns, `uwp_srs_bounds`, `uwp_due_all_idx`, 4 functions (backfill keeps `next_review_at`) | 004, 006, 012, 013, 015 | **E** | unknown |
| 018 content enrichment | `words.collocations`, table `content_audit_log`, `set_word_status`, constraint, RLS | 002 | **E** | likely C |
| 019 RLS baseline | RLS on and client grants revoked for the 001–009 tables | (any time) | **E** | unknown |
| 020 hash session tokens | data only: raw tokens become `h1:` + SHA-256 | 003 (019 recommended) | **E** | unknown |
| 021 content model and reading | 5 `words` and 8 `articles` columns, 4 constraints, 1 index, `set_article_status`, `set_word_status` v2 | 001, 002, 018 | **E** | unknown |
| 022 paths and scenarios | tables `learning_paths`, `scenarios`, 4 indexes, 3 functions, RLS | 003, 018 | **E** | likely C |
| 023 expressions and comparisons | table `word_comparisons`, 6 `words` columns, `scenarios.response_tasks`, 5 constraints, 2 indexes, `set_comparison_status` | 002, 018, 022 | **E** | likely C |
| 024 content pre-reviews | table `content_prereviews`, 2 indexes, RLS | 018 | **E** | likely C |

Not compared, which is a stated limit of the classifier:

- column defaults
- CHECK bodies other than 023's category rule
- index column lists (a digest is printed, but no reference digest exists)
- comments
- the data backfills of 012, 013 and 017

The function `find_words_with_relation_headword` is called by the API but is in no
migration. The API falls back without it (`supabase_repo.py` line 595).

**How to get the real classification:**

```bash
PGOPTIONS='-c default_transaction_read_only=on' \
psql "$AUDIT_DB_URL" -X -v ON_ERROR_STOP=1 -f backend/migrations/staging_audit.sql > ~/vocabist-audit.txt
python backend/tools/classify_migrations.py ~/vocabist-audit.txt
```

On Windows, use `backend/migrations/run_staging_audit.ps1`
(`docs/DATABASE_MIGRATION_RUNBOOK.md`, stage 3).

The classifier prints:

- one line per migration (class, objects as expected, file);
- every object that is not as expected, with the reason;
- either "Apply in this order, each in one transaction: …" or "STOP, do not apply anything",
  with the reasons.

It refuses to plan if:

- any in-scope migration is B, D or E;
- 001–009 are not all A;
- a migration is present while its dependency is missing (applied out of order);
- a data pre-check shows that 013 or 014 would refuse existing rows.

**Tested:** CI job `postgres` runs the audit against real PostgreSQL 16 with pgvector and
Supabase-like roles and default privileges:

| Database | Expected result | Asserted |
|---|---|---|
| fully migrated (001–024, legacy data) | 001–019 A, 020 A, 021–024 A | `--expect` |
| stopped after 015 | 001–015 A, 016–019 C, 020 E, 021–024 C | plan "016, 017, 018, 019, 021, 022, 023, 024"; applying the plan gives all A |
| altered (hand-edited `fsrs_retrievability`, `words.literal_meaning` as varchar, one 022 index dropped) | 017 D, 023 D, 022 B, rest A | plan says STOP |
| at 012 with two daily plans for one user and day | 013–024 C | plan stops before 013; applying 013 indeed fails with its own message |

The same job also checks:

- The schema and every row are unchanged: the `pg_dump` output is the same before and
  after running the audit twice.
- A session with `default_transaction_read_only=on` rejects DDL.

The pure tests are in `backend/tests/test_classify_migrations.py`.

## E. Migration-tracking diagnosis

- **Symptom.** The Dashboard Migrations page is empty, and the logs show
  `relation "supabase_migrations.schema_migrations" does not exist`.
- **Cause.**
  - Supabase's migration history is that table. Only the Supabase CLI creates and fills it
    (`supabase db push`, `supabase migration repair`).
  - Statements run in the SQL Editor, or with `psql`, are not recorded.
  - Vocabist's migrations have always been applied that way (`backend/migrations/README.md`:
    "Run via: Supabase Dashboard → SQL Editor").
  - The error comes from the Dashboard looking for a table that was never created. It is
    harmless and not a fault in the database.
- **Consequence.** There is no record of what was applied. The schema is the only evidence,
  which is why the audit reads the schema.
- **What not to do.**
  - Do not create `supabase_migrations.schema_migrations` by hand.
  - Do not run `supabase migration repair` now.
  - Either one would record migrations as applied without proof.
  - The repository's files (`NNN_name.sql` in `backend/migrations/`) are not in the CLI's
    layout (`supabase/migrations/<timestamp>_name.sql`) either.
- **Recovery, later and optional.**
  1. Once the audit shows A for everything, decide whether to adopt the CLI.
  2. If you adopt it: copy the files into `supabase/migrations/` with timestamp prefixes.
  3. Mark only the verified-A versions as applied
     (`supabase migration repair --status applied <version>`).
  4. Use `supabase db push` from then on.
  5. Until then, the audit output saved with each change is the history. The runbook keeps
     a before and after audit for every stage.

## F. Audit script

`backend/migrations/staging_audit.sql`, rewritten in this change.

**Read-only proof:**

1. Everything runs in `BEGIN READ ONLY; … ROLLBACK;`. PostgreSQL refuses any write inside it
   with SQLSTATE 25006.
2. The runbook and the PowerShell runner also open the session with
   `default_transaction_read_only=on`. CI proves that this rejects DDL.
3. The only SQL that runs dynamically is `query_to_xml(format('SELECT count(*) AS n FROM
   public.%I', …))`, for row counts.
4. `tests/test_classify_migrations.py` checks the text of the script:
   - exactly one BEGIN and one ROLLBACK;
   - no INSERT, UPDATE, DELETE, MERGE, DDL, GRANT, REVOKE, COPY, VACUUM, DO, CALL, LOCK or
     SET ROLE/SESSION;
   - only the psql meta-commands `\set \pset \qecho \if \else \endif \gset`, so no `\!`,
     `\o`, `\copy` or `\i`;
   - no reference to `password_hash`, `token_hash` or `email`. `session_token` appears only
     inside `count(*) FILTER (…)`.
5. In CI, the `pg_dump` output is identical before and after running the audit twice.

**Fixes compared with the earlier version (`9b80f46`):**

- **Names only, no definitions.** Added the `fp|…` fingerprint of columns, indexes,
  constraints, function bodies, grants and RLS, plus the classifier.
- **No extensions, triggers, policies, storage, auth or constraints.** Added sections 2, 6,
  9, 10, 11 and 13.
- **No warning that 013 or 014 would refuse existing data.** Added section 5b, with the
  same queries as the migrations' guards.
- **`SELECT count(*) FROM public.users` aborted the whole audit if a table was missing.**
  Counts now come from the catalog per existing table. The `user_sessions`, `storage` and
  `auth` sections are guarded with `\if`, and a missing privilege counts as "absent".
- **`\echo` went to the terminal, not to the `-o` file.** The script now uses `\qecho`.
- **Output format depended on the caller's flags.** The script sets the unaligned format
  itself.

**Windows PowerShell:** `backend/migrations/run_staging_audit.ps1` (runbook stage 3).

- Settings come only from `VOCABIST_AUDIT_HOST`, `_PORT`, `_USER`, `_DB` and `_PASSWORD`.
  If `_PASSWORD` is unset, you get a hidden prompt.
- The password is passed to psql through `PGPASSWORD` for that process only, then restored.
- The session uses `sslmode=require` and is read-only.
- The output must be outside the repository; the default is your home folder.
- It prints the SHA-256 of the output file.
- CI coverage:
  - Windows PowerShell 5.1 (job `powershell-5-1`) parses the script and checks that it
    refuses to run without settings.
  - PowerShell 7 (job `postgres`) runs it against the test database, checks the
    classification, and checks that it refuses to write inside the repository.

## G–I

- Backup: `docs/SUPABASE_BACKUP_AND_RECOVERY.md`.
- Staging separation: `docs/STAGING_ENVIRONMENT_SEPARATION.md`.
- The 10-stage plan with authorization gates: `docs/DATABASE_MIGRATION_RUNBOOK.md`.
