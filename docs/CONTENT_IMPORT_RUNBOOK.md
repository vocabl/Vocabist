# Production content import runbook (249 draft records)

This runbook imports the Real-world English and Easily Confused Words library into production as
drafts for review. Nothing is published: learners see a record only after an editor reviews and
publishes it in Admin → Content library.

| Item | Value |
|---|---|
| Workflow | `.github/workflows/prod-content-write.yml`: "Production content import (manual, WRITES 249 draft records)" |
| Tool | `backend/tools/library_write.py` (writes); the read-only phase is the reviewed dry run, `backend/tools/library_import.py` |
| Content | 100 situations and 149 comparisons, library version `library-2026-12-v1`, identical to the production dry run at `677e34e` (run 48476235587) |
| Written-content digest | `ba29d2d60ea13ff7a9b1c89074304d1a82bd5587143c43b5a9fa40b2f452e2d2` (SHA-256 of the rows the tool writes) |
| Writes | `public.scenarios` +100, `public.word_comparisons` +149, `public.content_audit_log` +249. All rows are status `REVIEW` (pending review) and provenance `AI_GENERATED`, with no reviewer set |
| Never | updates, deletes, publishing, migrations, or any user, progress, session or account table |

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

## 2. Verify a recent backup (owner; prerequisite)

Do this before starting the workflow. The workflow cannot check backups; you confirm with
`backup_verified = true`.

1. Supabase dashboard → the production project → Database → Backups.
2. Confirm that a scheduled backup completed within the last 24 hours, or that point-in-time
   recovery is enabled. Note its time.
3. If no recent backup is listed (for example, if the plan does not include backups), stop and
   decide first. One option is a manual export of `public.scenarios`, `public.word_comparisons`
   and `public.content_audit_log`. Neither this runbook nor the agent creates or changes backups
   without your separate authorisation.

## 3. Run it

Start "Production content import (manual, WRITES 249 draft records)" on `main` with:

| Input | Value |
|---|---|
| `confirm` | `insert-library-drafts` |
| `expected_project_sha256` | the fingerprint from step 1 |
| `expected_scenarios` / `expected_comparisons` | `100` / `149` (from the latest dry run) |
| `backup_verified` | `true` |

Then approve the `vocabist-production-db` deployment. Don't use "Start all waiting jobs".

What the job does, stopping at the first unexpected result:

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

**Restoring a backup** rolls back every production change since the backup, including learners'
progress. Use it only if something outside these three tables were damaged, which the import
cannot do.

## 5. Governance note

The write workflow uses the same protected environment and reviewer as the dry run (security
review S1). Optionally, before running it, create a separate environment such as
`vocabist-production-write` with self-review prevented and admin bypass disabled, and point the
workflow at it. That is a settings change the owner makes; this runbook does not make it.
