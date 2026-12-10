# Security review: production content-import dry run

December 2026. A code review of the read-only library dry run, meaning the workflow
`.github/workflows/prod-content-import.yml` and `backend/tools/library_import.py`.

The reviewer is the same AI agent that wrote this code, working as the GitHub user `vocabl`.
This is not an independent review: the owner should read this report and the diff before
approving any run.

## 1. Verdict

**CONDITIONAL PASS** for the code as of fix commit `397ef73` (the report and the secret-scan
fixture fix are in the next commit, with no change to the dry-run code). The workflow cannot modify production data. That rests on two things:

- **PostgreSQL enforcement:** the session is read-only, each query proves it, and a write is
  refused before any read.
- **The code itself:** it contains SELECT statements only and has no write path.

The conditions are governance, not code:

- the owner, not this agent, approves the run (S1);
- the owner accepts the open low and medium items (S8 to S10).

**Do not approve run [48467542170](https://github.com/vocabl/Vocabist/actions/runs/48467542170).**
It was dispatched at `1f04fa6` and would run that commit's code, which lacks the fixes below.
That code would not write to production either, but its evidence is weaker and it doesn't fail
closed. Reject that run. Then, after reviewing, start a new dry run on `main` and approve that
one yourself.

## 2. What was reviewed

**Commit `1f04fa6`:**
- `.github/workflows/prod-content-import.yml`
- `backend/tools/library_import.py`
- `backend/library_import_plan.py`
- `backend/tests/test_library_import_plan.py`
- `backend/tests/test_pg_library_dryrun.py`
- the content retitle in `rwe_services_social.py`
- the changes to the backend-auth-tests list

**Reused code:**
- `backend/tools/prod_migrate.py`: `Db`, `mask`, `scrub`, `first_error`, `RO_SETUP`, `Stop`,
  `say`
- `backend/tools/classify_migrations.py` (imported only)

**Environment and repository settings,** read with GET requests only.

**Fixes** are in `397ef73`. This report's commit also builds the test URL at run time and adds
one `.gitleaksignore` entry.

## 3. Execution path

1. **Trigger.** The only trigger is `workflow_dispatch` (lines 15–22), with one choice input
   (`dryrun`), and the job runs only `if: github.ref == 'refs/heads/main'` (line 33).
   - It has no `pull_request`, `pull_request_target`, `push` or schedule trigger.
   - It shares the concurrency group `vocabist-production-db` with the migration workflow, so the
     two never run at the same time.
2. **Environment gate.** The job uses `environment: vocabist-production-db` (line 36). GitHub
   holds it until a required reviewer approves, then exposes environment secrets to the job.
3. **Before the secret.** `actions/checkout@v4` runs with `persist-credentials: false`, then
   `actions/setup-python@v5` and `psql --version`. None of these steps receives the secret.
4. **Secret step** (lines 52–56). `VOCABIST_PROD_DB_URL` is set in this one step's environment,
   along with `STAGE`, which is passed as a variable and never interpolated into the shell. It
   runs `python tools/library_import.py dryrun --out $RUNNER_TEMP/library-import`. No packages
   are installed: only the standard library, repository code and the runner's `psql`.
5. **Connection setup** (`prod_migrate.Db.__init__`, lines 92–134):
   - **Secret handling:** the URL is popped from `os.environ` (line 93). The whole URL, password,
     user, host and project ref are masked (`::add-mask::` in Actions, and `scrub()` for
     everything the tool prints).
   - **Host rule:** only the Supabase session pooler (`*.pooler.supabase.com:5432`) is accepted
     for a non-local host.
   - **Password file:** a 0700 directory from `mkdtemp` in `/tmp`, outside the artifact path,
     holding a 0600 pgpass file.
   - **Child environment:** `psql` gets libpq variables only: the password-file path,
     `PGSSLMODE=require`, `PGREQUIREAUTH=scram-sha-256,md5` and no `PG*` variables inherited from
     the parent. The URL itself is excluded.
6. **Every query** is a separate `psql -X -q -v ON_ERROR_STOP=1` process (`Db.psql`, line 139).
   It runs `SET SESSION default_transaction_read_only = on` and `SET SESSION statement_timeout`
   first, then the command. The only arguments are fixed SQL text; no secret appears in the
   process list.
7. **Probe first** (`library_import.py:66–74`): `BEGIN; CREATE TEMP TABLE …; ROLLBACK`. The run
   continues only if PostgreSQL answered "cannot execute … in a read-only transaction". If the
   probe were accepted, the ROLLBACK would undo it, and the tool stops before any other query.
8. **Reads** (`read_live`, line 77 onward). Each is wrapped in
   `SELECT json_build_object('ro', current_setting('transaction_read_only'), 'v', (…))`
   (line 49), and the tool stops unless PostgreSQL reports `ro = on` for that very transaction.
   The reads are:
   - column names and types from `information_schema.columns`;
   - CHECK definitions from `pg_constraint`;
   - RLS visibility from `pg_class` and `pg_roles`;
   - the two status functions from `pg_proc`;
   - the content columns of `public.scenarios` and `public.word_comparisons`, with `reviewed_by`
     reduced to a boolean.
9. **Plan** (pure; `library_import_plan.plan`, line 115).
10. **Output and cleanup.** It writes `library-dryrun.json`, `library-dryrun.md` and, on a stop,
    `STOP.txt`. `db.close()` in `finally` (line 198) removes the password directory on success,
    a Stop, or any exception. The Summary step appends the Markdown, and the artifact uploads
    `$RUNNER_TEMP/library-import` only (30 days).

## 4. Secret protection

| Check | Finding |
|---|---|
| Environment protection | `required_reviewers`: user `vocabl`. `branch_policy`: only `main`. `prevent_self_review: false`, `can_admins_bypass: true`. See S1. |
| Can it run without approval? | Not through GitHub's gate. But `vocabl`, the identity this agent works as, is the reviewer and an admin, so the gate does not separate the agent from the owner (S1). |
| Pull requests and forks | No PR trigger. Fork PRs get no secrets, and the main-only branch policy refuses jobs from `refs/pull/*`. Fork PR runs need approval for first-time contributors. |
| Dispatch inputs | One choice value, re-checked by `argparse choices=["dryrun"]`, passed through `env`. No injection. |
| Branch changes | `main` has no branch protection (GET returns 404). Anyone who can push to `main` can change this workflow and then run it in the environment. That holder must still be approved (S1). |
| Logs and exceptions | Every line the tool prints from psql passes through `scrub()`. Stop messages are fixed text or the first `ERROR:` line, scrubbed (DETAIL lines, which can quote values, are dropped). Unexpected exceptions now print only their type (`library_import.py:193`); tested with an exception whose message holds a URL. |
| Command arguments and process list | Only SQL text. The password reaches psql as a file path. |
| Masked URL | The whole URL, password, user, host and ref are masked before any output. Not masked: port, database name and the pooler's IP address, which libpq can include in a connection error. These identify a shared Supabase pooler region, not the project. Values shorter than 6 characters are not masked (S11). |
| Password file | 0700 directory, 0600 file (tested), in `/tmp`, removed in `finally` (tested). On a cancelled or killed job it stays on the hosted runner VM, which GitHub discards. Never in the artifact path. |
| Artifacts | **The repository is public, so logs and artifacts are readable by any GitHub user.** The artifact holds library ids and titles (already public in the repository), stored row counts by status, the id and status of stored rows that match, CHECK definitions, function names and RLS flags. No credentials, no learner data, no stored row content; a test with sentinel values in stored rows checks this. |
| Third-party code | No action receives the secret. `actions/checkout`, `actions/setup-python` and `actions/upload-artifact` are pinned by tag, not commit SHA (S8). |
| Permissions | `contents: read` only. The default token is read-only and no step uses it. |

GitHub masking is not the only protection. The secret is popped from the process environment,
never passed in arguments, kept in a private file, and scrubbed from all output the tool produces.

## 5. Read-only enforcement

- **Enforced by PostgreSQL, not by convention.** After `SET SESSION default_transaction_read_only
  = on`, every new transaction in that session is read-only. The server then refuses INSERT,
  UPDATE, DELETE, MERGE, COPY FROM, all CREATE, ALTER and DROP, and nextval/setval. This applies
  to every role, including superusers. In utility commands the check runs before event triggers.
  These two statements come from PostgreSQL's documentation and source code, not from a test
  here.
  - On the CI test database, `test_postgres_refuses_writes_in_the_dry_run_session` sends UPDATE,
    DELETE and CREATE TABLE through `Db.psql` and gets "read-only transaction" each time
    (nextval/setval and DDL event triggers were not tested). An
    explicit `BEGIN` inherits the read-only default.
- **No silent fallback.**
  - The SET runs first with `ON_ERROR_STOP=1`; if it failed, psql would exit before the query.
  - If a pooler dropped the setting, each query's own `transaction_read_only` report would be
    `off` and the tool stops (`library_import.py:56`).
  - The probe runs before everything else and stops the run if accepted.
  - `test_fails_closed_if_the_read_only_setting_is_dropped` removes the SET on a real PostgreSQL
    server. The tool stops after the probe, writes no report, and leaves no table behind.
- **Pooler behaviour.** Supavisor's session mode (port 5432, the only port accepted) gives one
  client connection one server connection for its lifetime, so the SET applies to the queries in
  the same psql process. The transaction pooler (6543) is refused (tested). Not verified: whether
  Supavisor resets session settings before giving that server connection to the next client (S12).
- **Every statement is non-mutating.**
  - The tool's SQL is SELECT and SHOW, plus the probe inside BEGIN/ROLLBACK. A test asserts the
    query section contains no INSERT, UPDATE, DELETE, ALTER, DROP, TRUNCATE, COPY, GRANT or CALL,
    and exactly one CREATE (the probe).
  - The functions called are built-in (`json_*`, `pg_get_constraintdef`, `pg_get_userbyid`,
    `current_setting`). No user-defined function, procedure or view is called; SELECT fires no
    triggers. `Db.psql` is never called with `write=True`.
- **Rollback and cleanup.** Each psql process ends its session on exit, and an aborted
  transaction is rolled back by the server. The password directory is removed in `finally`.
- **No write path.** No import, update, delete, migration or schema step exists in this workflow
  or tool. `prod_migrate.py`'s write stages are not imported or reachable: only the `Db` class,
  helpers and `RO_SETUP` are used.

## 6. Planner correctness

- **Never updates or deletes.** The plan has no update action, and `update` is fixed at 0
  (`library_import_plan.py:158`). There is no import code yet.
- **Same id, same content:** `skip_identical`. **Same id, different content:** `skip_existing`,
  recording the stored status and whether it was reviewed. Both are tested.
- **Stored ids win over everything else** (line 134). An existing id can never become an insert,
  even if the draft has problems.
- **Duplicate detection** is checked in this order, all tested:
  1. same content hash under another id (added in the fix, line 141);
  2. same normalised title;
  3. for comparisons, the same headword set.

  It is deterministic: stored rows are read `ORDER BY id`, and the plan is a pure function (two
  runs compare equal). It catches only exact matches after normalisation; near-duplicate titles
  are not flagged. That is fail-safe for data (an extra draft), not for content.
- **Exactly once.** Every one of the 249 records is classified once, and the counts sum to
  100 and 149 (tested).
- **Schema checks:**
  - columns and types of both tables;
  - all 25 categories in `scenarios_category_check`;
  - `REVIEW` and `AI_GENERATED` accepted by the status and provenance checks, which must now
    exist (`not found` is a problem, line 201);
  - `set_scenario_status` and `set_comparison_status` present.

  The constraint names were confirmed on the migrated CI database. The real CHECK lengths and
  formats are re-checked per record.
- **RLS.** If row-level security hid rows from the role, everything would look new. This is now a
  schema problem (`row-level security may hide rows`), and the CI database confirms `sees_all`.
- **Nothing is published.** The dry run plans `REVIEW` and `AI_GENERATED` only and runs no
  publish or status function.
- **Learning history** is untouched. The only tables read are `scenarios` and `word_comparisons`;
  no user, progress or event table is read or written.
- **Duplicates.** The `lib-networking-event` title clash is fixed ("Joining a conversation at a
  networking event"). A wider search of the 100 situations against the 20 curated ones found
  nothing else:
  - fuzzy titles at a ratio of 0.8 or more give two pairs that are different situations ("A video
    interview" and "A job interview"; "An email introducing yourself" and "Introducing yourself");
  - no two dialogues share a first line;
  - comparisons share no titles, and the only shared headword set is the intended in/on/at pair
    (time and places);
  - no headword set is a subset of another.

## 7. Tests actually run

**Local** (Python 3.11, no FastAPI and no PostgreSQL in this sandbox):

| Suite | Result |
|---|---|
| `tests/test_library_import_plan.py` (19) and `tests/test_content_library.py` (18) | 37 passed |
| All backend tests that run without FastAPI | 482 passed, 0 failed (21 modules not collected: missing FastAPI/pydantic) |
| `tools/library_import.py dryrun --repo-only` | 100 and 149 inserts, 0 update / skip / duplicate / blocked |
| PostgreSQL tests | 5 skipped (no local server) |

**CI** (Backend tests run `48469208800` at `397ef73`, disposable PostgreSQL service database
`vocabist_test`, never Supabase):

| Job | Result |
|---|---|
| postgres | 141 passed, including `test_pg_library_dryrun.py` (3: full dry run, fail-closed, PostgreSQL refuses writes) and `test_pg_scenario_categories.py` |
| test | 1,084 passed |

**Covered by tests:**
- read-only transaction per query;
- a refused write, and the stop when a write is accepted;
- query failure, unexpected exception and cleanup;
- masking and the password file;
- no stored content in artifacts;
- same id with the same or different content;
- duplicates by content, title and headwords;
- all 249 records classified;
- no update or write statement.

**Not testable here:** Supavisor itself, GitHub's masking of `::add-mask::` values, and the
production schema.

## 8. Issues

| # | Severity | Where | Impact | Status / fix |
|---|---|---|---|---|
| S1 | **High** (governance) | Environment `vocabist-production-db`; `main` unprotected | The required reviewer is `vocabl`, the account this agent uses. Self-review is allowed, admins can bypass, and anyone with this token can push a workflow to `main` and approve its run. The approval gate does not stop the token holder. | **Open; settings not changed (out of scope).** Approve production runs only yourself. Give the agent a separate identity that is not an admin and not a reviewer. Add branch protection with required review on `main`. Set `prevent_self_review` and disable admin bypass for this environment. |
| S2 | Medium | `library_import.py:71` @1f04fa6 | The write probe ran last and outside a rolled-back transaction: a failed read-only setting was detected only after all reads, and the probe would have committed. | **Fixed** (`:66–74`): runs first, inside BEGIN/ROLLBACK, and stops the run. Tested in PostgreSQL. |
| S3 | Medium | `library_import.py:51` @1f04fa6 | Read-only status was checked once, on a separate connection. | **Fixed** (`:46–58`): every query proves `transaction_read_only = on` in its own transaction. |
| S4 | Medium | planner input | RLS hiding rows would produce false inserts and miss duplicates. | **Fixed:** visibility check becomes a schema problem. |
| S5 | Low | `library_import_plan.py` `schema_problems` | A missing status or provenance check passed silently. | **Fixed:** `not found` is a problem. |
| S6 | Low | `library_import_plan.py` `plan` | Identical content under another id and title would plan an insert. | **Fixed:** content-hash duplicate. |
| S7 | Low | `library_import.py` `main` | An unexpected exception printed a traceback (message included) and wrote no STOP. | **Fixed:** type only, plus STOP; cleanup unchanged. |
| S8 | Medium | workflow lines 41, 45, 66 | Actions pinned by tag. A moved or compromised tag runs on the same runner before or after the secret step. | **Fixed in the addendum** for this workflow (commit SHAs; upload-artifact removed). Still open in `prod-db-migrations.yml`. |
| S9 | Low | `prod_migrate.py:129–131` | `sslmode=require` does not verify the server certificate. SCRAM without channel binding allows an active man-in-the-middle on the runner's network path to relay the login. | **Fixed in the addendum:** `verify-full` against the pinned Supabase roots. |
| S10 | Low | public repository | Logs and artifacts are public. Contents are reviewed as safe (section 4); the pooler IP can appear in a connection error. | **Fixed in the addendum:** aggregates and error categories only; no artifact. |
| S11 | Info | `prod_migrate.py:82` | Values shorter than 6 characters are not masked or scrubbed. | **Open.** No secret is printed by design. A short database password would be weak anyway. |
| S12 | Info | Supavisor session mode | Whether session settings are reset between clients is unverified. If not reset, a later client could inherit read-only mode, which fails safe for data. | **Open.** A later writer should `SET SESSION default_transaction_read_only = off` explicitly, or use a fresh pooler. |
| S13 | Info | test fixture | A fake URL in `test_library_import_plan.py`, committed in `397ef73`, failed the gitleaks tree scan. | **Fixed:** now assembled at run time. The historical fingerprint is listed in `.gitleaksignore` as a reviewed false positive. |

## 9. What is and is not verified

**Verified by code review and tests:**
- the execution path;
- secret handling inside the tool;
- read-only enforcement and fail-closed behaviour on a real PostgreSQL server;
- planner behaviour on all 249 records;
- artifact contents;
- the environment and repository settings (read through the API).

**Not verified:**
- Any behaviour against production Supabase or the Supavisor pooler. No production connection
  was made, and the production schema, row counts and duplicates are unknown until a dry run is
  approved.
- GitHub's runtime masking.
- That the CI PostgreSQL version matches Supabase's. Read-only semantics are the same in
  PostgreSQL 13 and later.

CI passing is evidence about the code on a disposable database only, not about production.

## 10. Decision on run 48467542170

**Not recommended for approval.** It runs `1f04fa6`, without S2–S7. That code reads with
SELECT only, in a read-only session, so it would not change production data. But it probes for
writes only after reading, outside a rolled-back transaction, and checks read-only once on a
separate connection.

Instead, the owner should:
1. reject run 48467542170;
2. read this report and the diff `1f04fa6..HEAD` (S1: this review was written by the code's
   author);
3. start a new `Production content import (manual, dry run only)` run on `main`;
4. approve that run personally.

S8 and S9 can be fixed before or after; neither is a reason to block a read-only run.


## Addendum: hardening before the first production run

The owner asked for this round. It fixes S8 (for this workflow), S9 and S10. The reviewer is
still this agent, so it is not independent review.

- **TLS** (`prod_migrate.Db`, which the migration workflow also uses):
  - `PGSSLMODE=verify-full`: the chain must end at a trusted root and the certificate must name
    the pooler host.
  - `PGSSLROOTCERT=backend/tools/certs/supabase-prod-ca.crt`: only Supabase's two production roots
    are trusted, with no system CAs and no fallback.
  - `PGSSLMINPROTOCOLVERSION=TLSv1.2`.
  - The bundle's SHA-256 fingerprints are pinned in `SUPABASE_CA_SHA256` and checked before every
    connection. A changed, extra, missing or private-key-bearing bundle stops the run before it
    connects (tested).
  - Sources of the roots: the 2021 root is byte-identical in `supabase/cli` and
    `supabase/instantdb-to-supabase`, and the 2025 root comes from `supabase/cli`. Supabase's
    SSL docs recommend `verify-full` with a pooler host. Supabase's own importer connects to the
    pooler with certificate checking against this root.
  - If production's certificate does not verify, the run stops with `tls_verification_failed`
    before any query. It never retries insecurely.
- **Public output** (`tools/library_import.py`):
  - The log, the step summary and the local `summary.json`/`summary.md` hold only aggregate
    counts, schema check results and safe stop categories (`error_category`).
  - They never include production ids, titles or text, library ids, database error messages, SQL
    results or connection details. A test uses sentinel values in stored rows and errors to check
    this.
  - The workflow uploads no artifact and deletes its local output.
  - `first_error` and `Db.one` are no longer used, and the per-record plan is written only in
    `--repo-only` mode, which connects to no database.
- **Probe classification:** a probe that fails for any reason other than "read-only transaction"
  (TLS, connection, authentication) now stops with that category. Before, it would have been
  misreported as an accepted write.
- **Actions:** `actions/checkout` and `actions/setup-python` are pinned to the commit SHAs of the
  current `v4` and `v5` tags (`v4.4.0`, `v5.6.0`). A test requires every `uses:` to be a 40-hex
  SHA, a single use of the secret, and no artifact upload.

Still open: S1 (governance), S8 in `prod-db-migrations.yml`, S11 and S12. The approval for the
production dry run is made through the API, under the owner's account and with the owner's
explicit written authorisation for that one run.
