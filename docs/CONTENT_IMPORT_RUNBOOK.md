# Production content import runbook (library drafts)

This runbook imports the Real-world English and Easily Confused Words library into production as
drafts for review. Nothing is published: learners see a record only after an editor reviews and
publishes it in Admin → Content library.

| Item | Value |
|---|---|
| Workflow | `.github/workflows/prod-content-write.yml`: "Production content import (manual, WRITES library drafts)" |
| Tool | `backend/tools/library_write.py` (writes); the read-only phase is the reviewed dry run, `backend/tools/library_import.py` |
| Content | 100 situations and 149 comparisons, library version `library-2026-12-v1`, identical to the production dry run at `677e34e` (run 48476235587) |
| Written-content digest | `ba29d2d60ea13ff7a9b1c89074304d1a82bd5587143c43b5a9fa40b2f452e2d2` (SHA-256 of the rows the tool writes) |
| Writes | `public.scenarios` +100, `public.word_comparisons` +149, `public.content_audit_log` +249. All rows are status `REVIEW` (pending review) and provenance `AI_GENERATED`, with no reviewer set |
| Never | updates, deletes, publishing, migrations, or any user, progress, session or account table |
| Status | First edition (the table above) imported in run 49227503197 (14 Dec 2026). Second edition: see "Second edition" below |

## Second edition (library-2026-12-v2)

The second-edition situations and comparisons (`backend/content_library/v2`, docs/CONTENT_EXPANSION_PHASE2.md)
are added to the same library registry after the first edition, so this workflow and tool import them
unchanged:

- First-edition rows already in production are classified `skip_identical`, or `skip_existing` if an
  editor changed them. They are never overwritten.
- Second-edition records are `insert`, `duplicate` (same content, title or headword set as a live row)
  or `blocked`.

The counts and the written-content digest above describe the first edition only. For the second edition:

1. Run the dry run (`prod-content-import.yml`) on `main`. Its insert counts are the expected counts.
   It must show 0 blocked.
2. Take a new independent backup (docs/INDEPENDENT_CONTENT_BACKUP_RUNBOOK.md §7). A backup made
   before the second edition fails the gate with `version_mismatch`, because the library version
   changed.
3. Start this workflow with the dry-run counts as `expected_scenarios` / `expected_comparisons`, plus
   `backup_run_id`, then follow §3.

The in-app "Import" button imports the first edition only. Second-edition records reach production
only through this workflow.

## Track B: word collections, listening and drills (`prod-content-v2.yml`)

The three word collections, the listening exercises and the Listen and Repeat drills have their
own workflow, **Production content v2**, backed by `backend/tools/content_v2_import.py`. It
requires migration 030 (`prod-db-migrations.yml`, stage `m030`).

| Input | Value |
|---|---|
| stage | `dryrun` (read-only) or `import` (writes REVIEW drafts) |
| kind | `words`, `listening` or `drills` |
| expected_project_sha256 | required for dryrun and import: the full 64-hex SHA-256 of the project ref (not the 12-hex ai-audit fingerprint) |
| confirm | `insert-words-drafts`, `insert-listening-drafts` or `insert-drills-drafts` |
| expected_counts | from the dry run, for example `real_world_english=607,idioms_expressions=350,phrasal_verbs=195`, `385` or `1032` |
| backup_verified, backup_run_id, backup_max_age_hours | the new format 2 backup made just before this import |

The full owner sequence (030, then for each kind a backup followed by its import, then review) is
in `docs/TRACK_B_OPERATIONS_RUNBOOK.md`. The sections below describe the v1 import of situations
and comparisons.

## 1. Confirm the target project (owner)

The repository holds no project identifier, deliberately: it was removed after the password
incident. So the import needs a fingerprint of the project you intend.

1. In the Supabase dashboard, open the production project. Its reference ID is in the URL
   (`supabase.com/dashboard/project/<ref>`) and under Project Settings → General.
2. On your own machine, run `printf '%s' '<ref>' | sha256sum`.
3. Pass the 64-character result as `expected_project_sha256` when you start the workflow.

The tool takes the project ref from the connection's user name. With the session pooler that is
always `postgres.<ref>`, and it decides which project the pooler connects to. If its SHA-256
differs from your fingerprint, the run stops before reading anything (`project_mismatch`). It
checks again on the write connection.

The log shows only the first 8 characters of the fingerprint. A project ref is 20 random letters,
so the fingerprint does not reveal it.

## 2. Create and verify an independent backup (owner; prerequisite)

The Supabase Free plan has no managed backups, so the import is gated on a backup this repository
creates itself. Follow `docs/INDEPENDENT_CONTENT_BACKUP_RUNBOOK.md` §7:

1. Run "Production content backup (manual, READ-ONLY, encrypted)" with your project fingerprint
   (step 1 above) and approve it. It reads production only, encrypts the three target tables, and
   proves the encrypted file restores into a disposable PostgreSQL.
2. Note the run id and confirm the job summary says `backup_created_and_verified`.
3. Keep an offline copy of the artifact and of the key.

The import workflow's `backup-gate` job then re-verifies that backup (decrypt, checksums, project
fingerprint, freshness, repository versions, disposable restore). `backup_verified = true` remains
your own confirmation that you reviewed it. It does not replace the gate, and nothing sets it for you.

## 3. Run it

Start "Production content import (manual, WRITES library drafts)" on `main` with:

| Input | Value |
|---|---|
| `confirm` | `insert-library-drafts` |
| `expected_project_sha256` | the fingerprint from step 1 |
| `expected_scenarios` / `expected_comparisons` | `100` / `149` (from the latest dry run) |
| `backup_verified` | `true` |
| `backup_run_id` | the run id of the successful backup workflow run (step 2) |
| `backup_max_age_hours` | `24` (1 to 72) |

Then approve the `vocabist-production-db` deployment twice: first `backup-gate`, then the import
job, which starts only if the gate passed. Don't use "Start all waiting jobs".

What the job does, stopping at the first unexpected result:

0. `backup-gate` (before any production access): checks that the backup run is this repository's
   backup workflow on `main`, successful, with an unexpired artifact; then decrypts the backup and
   checks checksums, project fingerprint, age, repository versions and a disposable restore. It
   holds the backup key but not the database URL;
1. validates the inputs;
2. connects with TLS `verify-full` to the pinned Supabase roots and checks the project
   fingerprint;
3. runs the reviewed read-only checks:
   - the write probe is refused;
   - every query is read-only;
   - the schema, all 25 categories, RLS visibility and the status functions are as expected;
   - the two target tables have no user triggers;
   - the audit table's columns are as expected;
4. plans again from the live rows. The plan must insert exactly the expected counts, with nothing
   blocked. If every record is already stored with identical content, it reports
   `already_imported_nothing_written` and stops successfully;
5. writes in one transaction:
   1. `SET TRANSACTION READ WRITE`;
   2. locks both tables against concurrent writes;
   3. re-checks that the stored ids are exactly those read in step 3, and otherwise rolls back
      (`state_changed_rolled_back`);
   4. `INSERT … ON CONFLICT (id) DO NOTHING`, with the inserted count required to equal the plan;
   5. adds the audit rows;
   6. confirms every new row is `REVIEW`, `AI_GENERATED` and unreviewed.

   Any error rolls the whole transaction back;
6. verifies in a new read-only session:
   - every planned record is stored, pending review;
   - rows stored before the run are unchanged.

The log and the job summary show only counts and fixed categories. No artifact is uploaded.

## 4. If something goes wrong

| Situation | What happened | What to do |
|---|---|---|
| Any `STOP: …` before the write, such as `project_mismatch`, `plan_differs_from_expected_counts` or `schema_problems` | Nothing was written | Run the dry run again and compare; fix the cause or adjust the expected counts |
| `backup-gate` fails (for example `backup_expired`, `project_mismatch`, `checksum_mismatch`) | Nothing was read from or written to production | Take a new backup, or fix the cause named in the category |
| `…_rolled_back` | The transaction failed and PostgreSQL rolled it back, so nothing was written | Run the dry run; it should show 0 stored library rows |
| `connection_failed_outcome_checked_by_verification`, then `write_reported_failure_but_rows_exist` | The connection broke at commit, but the import committed | Run the dry run. If it shows 249 stored with identical content, the import is complete |
| An editor finds the content unsuitable after import | Rows are pending review and invisible to learners | Reject (archive) them in Admin → Content library. Nothing else is needed |
| The import must be undone entirely, before anything is published | — | Use the targeted removal below, with separate authorisation. Not a restore |

**Targeted removal.** This is not automated and has not been run; it needs your explicit
authorisation. It deletes only rows that are still exactly as imported, so editors' work is kept:

```sql
BEGIN;
DELETE FROM public.content_audit_log WHERE details->>'source' = 'prod-content-write'
  AND (word_id LIKE 'scenario:lib-%' OR word_id LIKE 'comparison:lib-%');
DELETE FROM public.scenarios WHERE id LIKE 'lib-%' AND status = 'REVIEW'
  AND provenance = 'AI_GENERATED' AND reviewed_by IS NULL;
DELETE FROM public.word_comparisons WHERE id LIKE 'lib-%' AND status = 'REVIEW'
  AND provenance = 'AI_GENERATED' AND reviewed_by IS NULL;
-- check the three row counts (at most 249, 100, 149) before COMMIT; otherwise ROLLBACK
COMMIT;
```

**Restoring a whole database** would roll back every production change since the backup,
including learners' progress, and the independent backup holds only these three tables anyway. Do
not do that. If rows that existed before the import need recovering, restore those rows only, by id,
as in `docs/INDEPENDENT_CONTENT_BACKUP_RUNBOOK.md` §9.

## 5. Governance note

The write workflow uses the same protected environment and reviewer as the dry run (security
review S1). Optionally, before running it, create a separate environment such as
`vocabist-production-write` with self-review prevented and admin bypass disabled, and point the
workflow at it. That is a settings change the owner makes; this runbook does not make it.
