# Independent content backup and recovery runbook

The Supabase project is on the Free plan: no scheduled backups and no point-in-time recovery.
Before the production content import (100 situations, 149 comparisons, 249 audit rows) this
repository provides its own backup: encrypted, stored outside the production database, and proven
restorable before the import workflow will run. Nothing here upgrades Supabase or creates another
project.

| Item | Value |
|---|---|
| Backup workflow | `.github/workflows/prod-content-backup.yml` (manual, read-only toward production) |
| Tool | `backend/tools/content_backup.py` (`backup`, `verify`, `decrypt`, `run-evidence`) |
| Import gate | job `backup-gate` in `.github/workflows/prod-content-write.yml` |
| Tests | `backend/tests/test_content_backup.py` (disposable PostgreSQL only) |
| Nothing in this work | writes to production, runs a migration, deploys, or touches Render |
| Status | Implemented and tested against disposable PostgreSQL in CI. **No production backup exists yet.** One exists only after an owner-approved run of the backup workflow has succeeded (§7) |

Four things are kept apart on purpose. A backup is only useful after the first three; the fourth
is an emergency procedure that needs its own authorisation.

| Stage | Question it answers | Where |
|---|---|---|
| 1. Backup creation | Is there an encrypted copy of the target tables, taken from the intended project? | §4 |
| 2. Integrity verification | Is the stored file complete, unmodified, decryptable and recent? | §5 |
| 3. Restore verification | Can it be restored into an empty database, and does the result equal what was backed up? | §6 |
| 4. Production recovery | How do I repair production from it? | §9 |

## 1. What was investigated and chosen

| Option | Verdict |
|---|---|
| CSV export of the three tables | Rejected. No column types, defaults, constraints, indexes, RLS or grants; a restore means guessing the schema, and CSV round-trips can change JSONB, timestamps and NULLs. |
| `pg_dump` plain SQL | Works, but it is not self-checking, and a truncated file can still look valid. |
| **`pg_dump` custom format, only the three tables, on an exported snapshot** | **Chosen.** It carries schema and data together, `pg_restore --exit-on-error --single-transaction` fails as a whole on any problem, and `--strict-names` fails if a table is missing. |
| Whole-database dump | Rejected. It would copy every learner's account, progress and sessions (personal data) into an artifact that is hard to protect, and it makes "restore" mean overwriting live learner progress. |
| Supabase managed backups / PITR | Not available on Free. |
| Table copies inside the production database | Rejected. A copy in the same database is not independent of it. |

Consistency: one psql session holds a `REPEATABLE READ READ ONLY` transaction and exports its
snapshot. `pg_dump --snapshot`, the catalog description and the row digests all describe that one
state, and the tool checks that the digests are still identical after the dump.

### What is covered, and why that is enough

The import (`library_write.py`) only inserts into three tables and never updates or deletes. These
are everything a recovery of that work needs:

| Object | Covered | Reason |
|---|---|---|
| `public.scenarios`, `public.word_comparisons`, `public.content_audit_log` | schema and all rows | the tables the import writes |
| Columns, defaults, NOT NULL, CHECK / PRIMARY KEY constraints | yes (in the dump, and compared after restore) | restore must enforce the same rules |
| Indexes | yes | same |
| Triggers | none exist (the import refuses if any do); the catalog records and compares the list | same |
| Row level security flag and policies | yes | the tables are RLS-enabled with no policies, API (`service_role`) only |
| Grants (`service_role`, `anon`, `authenticated`) | yes (dump ACLs, plus a catalog compare) | the API depends on them |
| `content_audit_log_id_seq` | yes, with its value | keeps new audit ids from colliding |
| `set_scenario_status`, `set_comparison_status`, `set_word_status` | yes, as `functions.sql` with their grants | they write these tables and the audit log |
| Foreign keys | none exist on the three tables | nothing else must be restored first |
| `words`, `articles`, `users`, progress, sessions, analytics | **not** covered | the import does not touch them; including them would add personal data |
| Roles `anon`, `authenticated`, `service_role` | recreated as empty roles in the rehearsal only | they exist in every Supabase project |
| Migrations | hashed (018, 022, 023, 026), not copied | the repository is the source for them |

Why a narrow backup is sufficient: the only production change is `INSERT` into these tables, so
their previous state is the complete "before" picture. A broader backup would not make that
recovery more reliable, only more sensitive. If you later widen the import to other tables, extend
`TABLES` in the tool and the tests first.

The audit log holds editor identifiers and review reasons, and the scenarios and comparisons are
unpublished drafts. That is why the file is encrypted even though no learner data is in it.

### Format 2 (Track B): words, topics, listening and drills

The Track B import (`tools/content_v2_import.py`) writes `words` and the migration 030 tables, so
`content_backup.py` now writes format `vocabist-content-backup/2`. Format 1 bundles are refused by
the restore and by every gate.

| Object | Covered in format 2 |
|---|---|
| `scenarios`, `word_comparisons`, `content_audit_log` | always, as in format 1 |
| `topics`, `words` | always: schema, rows, indexes and the `set_updated_at` trigger function on `words` |
| `listening_exercises`, `pronunciation_drills` | when present (after migration 030), with `set_listening_status` and `set_drill_status` |
| `set_scenario_status`, `set_comparison_status`, `set_word_status` | always, in `functions.sql` |
| `pg_trgm` | recorded, and recreated in the same schema as production before the restore |
| `word_embeddings` | **not** covered: derived data that can be rebuilt (needs `vector`) |

Other details:
- The catalog query runs with `search_path=pg_catalog` on both sides, so a schema-qualified type
  compares the same in production and in the disposable restore.
- Row digests are ordered by the text of each row (`to_jsonb(row)`), which works for `topics`
  (key `slug`) as well as the `id` tables.
- The restore is one `psql -1` script in this order: extensions, pre-data, `functions.sql`, data,
  post-data.
- Gates pass `--require-tables`:
  - the v1 import requires `scenarios,word_comparisons,content_audit_log`;
  - a v2 import requires the tables of its kind plus the audit log.

`words` holds no learner data, but learner progress, saved words and review state reference it.
That shapes recovery:

- **Never TRUNCATE, DELETE or replace `words` or `topics` in production.** The foreign keys
  cascade into learner progress.
- A recovery of Track B words means rejecting the imported rows (they are REVIEW drafts) or
  restoring into a disposable database and comparing. It never means overwriting the live table.
- Restoring `words` into a disposable database is the supported check. A production restore of
  `words` needs its own reviewed plan (§9).

## 2. Storage, and an important fact about GitHub artifacts

- **This repository is public** (checked with the GitHub API: `private: false`). Artifacts of a
  public repository can be downloaded by any signed-in GitHub user, so an artifact is **not**
  private storage. Confidentiality rests entirely on the encryption and the key.
- The workflow uploads only: `backup.tar.gpg` (encrypted), `manifest.public.json` (counts,
  timestamps, checksums, the first 8 characters of the project fingerprint, the key id) and
  `SHA256SUMS`. The plaintext dump exists only in the runner's temporary directory and is deleted
  at the end of the job. The log and job summary hold fixed categories and counts only.
- GitHub encrypts artifacts at rest, but that does not limit who may download them, so it is not
  relied on.
- Retention is 14 days (`retention-days: 14`), then GitHub deletes the artifact. Repository limit:
  90 days.
- **Keep an offline copy** (§7). Artifact storage is a convenience and a short-term delivery
  channel for the import gate, not your only copy.
- Another private store (for example an encrypted bucket of your own) is possible later. None is
  configured, and nothing here needs one.

## 3. Encryption and the key

- The bundle (a tar of `manifest.json`, `catalog.json`, `functions.sql`, `content.dump`) is
  encrypted with GnuPG symmetric encryption, AES-256, salted and iterated key derivation
  (SHA-512, high iteration count) and integrity protection. Depending on the GnuPG build, that is
  an MDC or the OCB mode. A changed or truncated file fails to decrypt. GnuPG is a standard tool,
  so recovery does not depend on this repository. Decrypt with GnuPG 2.4 or later, the version on
  the GitHub runner: an older 2.2 cannot read OCB files.
- The passphrase is a random 256-bit value (44 base64 characters), held in the GitHub environment
  secret `VOCABIST_BACKUP_KEY` of `vocabist-production-db`. It is read from the environment only,
  masked, never passed on a command line, never written to disk by the tool, and not in the
  repository, the log, a summary or an artifact. GnuPG receives it on standard input. The
  production-facing `psql` and `pg_dump` processes get an environment without it (tested).
- The manifest records a `key_id` (a one-way 12-character digest) so you can tell which key a file
  needs without revealing the key.
- Trade-off: the key is available to workflow runs that the environment's reviewer approves, so
  anyone who can approve and edit workflows on `main` could read it. Mitigations: required
  reviewer, branch protection on `main`, and the pinned, reviewed workflow. A public-key scheme
  would keep the key out of GitHub altogether, but then the gate could not decrypt and rehearse
  the restore, which is a requirement here.

### Generating and keeping the key (owner)

1. Generate it on your own machine: `python3 -c "import secrets,base64;print(base64.b64encode(secrets.token_bytes(32)).decode())"`
   (or `openssl rand -base64 32`).
2. Store it in **two independent places** you control, for example a password manager and a
   printed copy in a safe. Losing the key makes every backup made with it unreadable, and nobody,
   including GitHub, can recover it.
3. Add it to GitHub: Settings → Environments → `vocabist-production-db` → Environment secrets →
   `VOCABIST_BACKUP_KEY`.
4. Never paste it in a chat, an issue, a commit or a workflow input.
5. Rotation: create a new key for each backup campaign. Keep an old key until every backup made
   with it has been deleted (the manifest's `key_id` tells you which). To rotate, replace the
   secret, then take a new backup. Do not delete an old key while a backup you may need still uses
   it.
6. If the key may have leaked: replace the secret, delete the artifacts and offline copies that
   used it (§8), and take a new backup. The content is draft editorial text and audit entries, not
   credentials, but treat the leak as an incident.

## 4. Stage 1: backup creation (owner-operated, not run by the agent)

The workflow stops at the first failed check, uploads nothing on any failure, and never writes to
production.

1. Starts only by hand, on `main`, in the protected environment `vocabist-production-db`, with
   `confirm = create-content-backup` and `expected_project_sha256`.
2. Connects with the existing hardened driver (`prod_migrate.Db`): session pooler only, TLS
   `verify-full` against the pinned Supabase roots, password in a 0600 file, everything masked.
3. **Project identity, before the first production read.** The project ref is taken from the
   connection's user name (`postgres.<ref>`), exactly as the import does. Its SHA-256 must equal
   `expected_project_sha256` (`project_mismatch` otherwise). The fingerprint is an *expected*
   value that you supply from the dashboard. It is not evidence that a backup exists. Limit: this
   identity comes from the pooler user name that routes the connection, as in the import. It is
   not a second, server-side attestation. The pooler and the project's own password decide which
   project answers, and a wrong tenant fails to authenticate.
4. Opens `BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY`, confirms `transaction_read_only = on`,
   exports the snapshot, then reads the catalog and row digests and runs `pg_dump` on it.
5. Refuses to continue if a covered table or function is missing, if `pg_dump` is older than the
   server, or if anything differs between the two digest reads.
6. Builds the bundle, encrypts it, and records its SHA-256.
7. Runs stages 2 and 3 below on the encrypted file. Only if they pass are the three files copied
   to the output folder and uploaded.

The manifest (inside the encrypted file) records: timestamp from the database, run id, full
project fingerprint, covered tables and functions, row counts, SHA-256 row digests, library
version, schema fingerprint, source server and `pg_dump` major versions, SHA-256 of migrations
018, 022, 023 and 026, and a SHA-256 of every member. `manifest.public.json` repeats only what is
safe to publish.

**PostgreSQL versions.** Find the production major version first: Supabase dashboard → SQL
editor → `SHOW server_version;`, or Project Settings → Infrastructure. The workflow installs the PostgreSQL 17 client and rehearses in a
`postgres:17` container. `pg_dump` must be at least the server's major version, and the tool
stops if not. If your Supabase project runs a newer major than 17, change `17` in both workflows.
If it runs an older major (for example 15), the dump still restores into 17, and the catalog
comparison will stop the run if the two majors format any definition differently. A stop is a
safe outcome, and it names only a category such as `schema_mismatch_objects`.

## 5. Stage 2: integrity verification

Run automatically after creation, and again in the import gate. It works on the encrypted file
alone and fails closed:

| Check | Fails with |
|---|---|
| bundle and manifest present, manifest parses | `backup_missing`, `manifest_invalid` |
| file SHA-256 and size equal the manifest | `checksum_mismatch` |
| key matches the manifest's `key_id`; file decrypts and passes GnuPG's integrity check | `wrong_key`, `decryption_failed` |
| exactly four members, plain files, bounded size | `incomplete_backup`, `bundle_malformed` |
| each member's SHA-256 equals the inner manifest | `member_checksum_mismatch` |
| covered tables and functions are the expected set | `incomplete_backup` |
| public and inner manifest agree (id, time, run id) | `manifest_mismatch` |
| inner project fingerprint equals the expected one | `project_mismatch` |
| age within the window and not in the future | `backup_expired`, `backup_timestamp_in_future` |
| library version and migration hashes equal this checkout | `version_mismatch` |

By hand, with only standard tools (no repository needed):

```bash
sha256sum -c SHA256SUMS                      # ciphertext and manifest checksums
printf '%s' "$KEY" > key.txt && chmod 600 key.txt
gpg --batch --pinentry-mode loopback --passphrase-file key.txt -d -o bundle.tar backup.tar.gpg
tar -tf bundle.tar                           # exactly: manifest.json catalog.json functions.sql content.dump
shred -u key.txt 2>/dev/null || rm -f key.txt
```

Decrypt into a private folder, never into a synced or shared one, and delete it when done.

## 6. Stage 3: restore verification

`verify` restores the decrypted bundle into a disposable database it creates and drops
(`vocabist_restore_<random>`) on a local PostgreSQL given by `VOCABIST_RESTORE_ADMIN_DSN`. The
host must be loopback, or the run stops with `restore_database_not_local`. The production URL is
removed from the environment, and no `PG*` variable is passed on. So the restore can neither read
nor write production, and it works even if production is unreachable (tested). Checks:

1. the archive lists exactly the three tables' data, no fewer and no more (no learner table);
2. `pg_restore --exit-on-error --single-transaction` succeeds;
3. `functions.sql` runs;
4. a catalog query on the restored database equals the one taken from production at backup time:
   columns, defaults, constraints (and that they are validated), indexes (and that they are
   valid), triggers, RLS flag and policies, grants, functions (body hash, security, settings,
   grants), and the sequence value;
5. row counts and a SHA-256 digest of every table's rows equal the digests from the snapshot.

Anything else stops the run, for example `schema_mismatch_objects`, `row_digest_mismatch` or
`restore_failed_*`. The disposable database is dropped in every case.

## 7. Owner setup and the first approved backup

Nothing below has been run for you. Each step is yours.

**One-time setup**

1. Review the commit: `.github/workflows/prod-content-backup.yml`, `backend/tools/content_backup.py`, the
   `backup-gate` job in `prod-content-write.yml`, and this runbook.
2. Generate and store the key (§3), then add the environment secret `VOCABIST_BACKUP_KEY` to
   `vocabist-production-db`. `VOCABIST_PROD_DB_URL` is already there.
3. Settings → Environments → `vocabist-production-db`: confirm "Required reviewers" is on, and
   enable "Prevent self-review" if a second reviewer is available. With a single maintainer,
   self-review cannot be prevented without blocking every run, so the manual approval is then
   your own deliberate second step.
4. Confirm branch protection on `main`, because the key is available to approved runs of workflows
   on `main`.
5. Confirm the production PostgreSQL major version (§4, "PostgreSQL versions"). If it is above 17,
   change `17` in both workflows before the first run.

**First backup**

1. On your machine: `printf '%s' '<project ref>' | sha256sum`. The ref is in the dashboard URL.
2. GitHub → Actions → "Production content backup (manual, READ-ONLY, encrypted)" → Run workflow
   on `main` with `confirm = create-content-backup` and the 64-character fingerprint.
3. Approve the `vocabist-production-db` deployment for this run only. Do not use "Start all
   waiting jobs".
4. Read the job summary. You want `backup_created_and_verified`, seven passed restore checks, row
   counts that match what you expect, and the first 8 characters of your fingerprint. A `STOP:` line
   names the failed category; no artifact is uploaded then.
5. Record the **run id** (the number in the run's URL), the backup id and the ciphertext SHA-256
   from the summary.
6. Download the artifact (`gh run download <run id> -n vocabist-content-backup-<run id>`), run
   `sha256sum -c SHA256SUMS`, and store a copy offline, in a place only you can read. The copy is
   unreadable without the key, so protect the key as carefully as the file.
7. Optional but recommended: decrypt it with plain `gpg` (§5) and restore it into a local
   PostgreSQL (§9, steps 1 to 3). That proves recovery works without GitHub or this repository.
8. Only now consider the import (`docs/CONTENT_IMPORT_RUNBOOK.md`).

**Using it for the import.** Start the import workflow with the usual inputs plus
`backup_run_id` (step 5) and `backup_max_age_hours` (default 24, at most 72). `backup_verified`
stays an explicit confirmation by you and is never set automatically. Two approvals of
`vocabist-production-db` follow, one for `backup-gate` and one for the import job. The gate has the
backup key but not the database URL, and the import job starts only if the gate passes. The
gate rejects:

- a run that is not this repository's backup workflow on `main`, started by hand and successful,
  or an expired or missing artifact (`backup_run_not_acceptable`, `backup_artifact_*`);
- a missing, corrupted, incomplete, wrong-project, expired, wrong-version or unrestorable backup
  (the stage 2 and 3 categories above).

The existing safeguards of the import are unchanged: `confirm = insert-library-drafts`, expected
counts 100 / 149, fingerprint check on the live connection, TLS, schema and RLS checks, locks,
single transaction, idempotency and rollback.

Not checked by the gate: that production's schema *at import time* equals its schema at backup
time. The 24-hour default window limits that gap, and the import's own schema checks still run. Take
a new backup if anyone has changed these tables since.

## 8. Retention and safe deletion

- GitHub artifact: deleted automatically after 14 days. To delete earlier:
  `gh api -X DELETE repos/vocabl/Vocabist/actions/artifacts/<artifact id>`
  (`gh api repos/vocabl/Vocabist/actions/runs/<run id>/artifacts` lists the ids).
- Offline copy: keep the last verified pre-import backup until the import is verified and the
  content has been reviewed, then at least 30 days more, or longer if you choose. Then delete the
  file, any decrypted folder and any local database restored from it. Use `shred -u` where it is
  effective; on SSDs and cloud-synced disks deletion cannot be proven, so keep decrypted material
  off those.
- Key: delete a key only after every backup that used it is gone. Record the `key_id` of each
  retained backup next to its key.
- Never commit a backup, a decrypted bundle or a key. `.gitignore` does not cover them, so keep
  them out of the working copy.

## 9. Stage 4: production recovery

**Never restore this backup over the production database.** The backup holds three tables only,
and a whole-database restore would overwrite learners' progress. The import only inserts, so the
usual remedy is targeted.

Decision order:

1. **Import rolled back or never committed:** nothing to do. Re-run the dry run.
2. **Imported rows are wrong or unwanted, before publication:** use the targeted removal in
   `docs/CONTENT_IMPORT_RUNBOOK.md` §4 (deletes only rows still exactly as imported), with your
   separate authorisation. The backup is not needed for this.
3. **Rows that existed before the import were changed or lost** (the import cannot do this; assume
   another cause): recover those rows only, by id, as below.

**Restore into a disposable PostgreSQL** (local Docker, never production)

```bash
docker run --rm -d --name vocabist-restore -e POSTGRES_HOST_AUTH_METHOD=trust -p 55432:5432 postgres:17
export PGHOST=localhost PGPORT=55432 PGUSER=postgres
createdb vocabist_restore
for r in anon authenticated service_role postgres; do psql -d vocabist_restore -c "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='$r') THEN CREATE ROLE $r NOLOGIN; END IF; END \$\$"; done
pg_restore --no-owner --exit-on-error --single-transaction -d vocabist_restore content.dump
psql -d vocabist_restore -v ON_ERROR_STOP=1 -1 -f functions.sql
```

Or let the tool do it and report: `VOCABIST_BACKUP_KEY=… VOCABIST_RESTORE_ADMIN_DSN=postgresql://postgres@localhost:55432/postgres python backend/tools/content_backup.py verify --bundle backup.tar.gpg --manifest manifest.public.json --out out --expect-project-sha256 <fingerprint> --max-age-hours 720`
(the age limit is only for rehearsals of an old file; it is not the import window).

**Recover rows, in a transaction and by id** (needs your explicit authorisation; run it in the
Supabase SQL editor or `psql` with the production session pooler):

1. In the restored copy, export the rows you need, for example
   `\copy (SELECT * FROM public.scenarios WHERE id IN ('…')) TO 'rows.csv' CSV`.
2. In production:

   ```sql
   BEGIN;
   CREATE TEMP TABLE r (LIKE public.scenarios INCLUDING DEFAULTS);
   \copy r FROM 'rows.csv' CSV
   -- count, and list ids only, of rows missing in production and of rows that differ:
   SELECT count(*) FROM r WHERE id NOT IN (SELECT id FROM public.scenarios);
   INSERT INTO public.scenarios SELECT * FROM r ON CONFLICT (id) DO NOTHING;
   -- check the counts, then COMMIT; otherwise ROLLBACK
   COMMIT;
   ```

   Re-inserting missing rows is safe. Overwriting a row that exists but differs is an edit of
   live editorial content: decide that row by row, never in bulk. The same applies to
   `word_comparisons` and `content_audit_log` (audit rows are append-only; re-insert only missing
   ids and let `content_audit_log_id_seq` continue past the highest restored id with
   `SELECT setval('public.content_audit_log_id_seq', (SELECT max(id) FROM public.content_audit_log))`).
3. Confirm with the dry run, then drop the disposable database and its files (§8).

**Partial failures**

| What happened | Meaning | Action |
|---|---|---|
| Backup job stopped at any check | nothing was uploaded; production was only read | read the category, fix, run again |
| Backup succeeded, the rehearsal inside it failed | the job fails and uploads nothing | same; do not use any earlier file you cannot verify |
| Artifact downloads but the checksum differs | corrupted or replaced | discard it, take a new backup |
| Key lost | the file cannot be read | take a new backup with a new key; delete the unreadable file |
| Gate says `backup_expired` | the file is older than the window | take a new backup; do not raise the window to make it pass |
| Gate says `version_mismatch` | the repository's migrations or library changed after the backup | take a new backup from the current `main` |
| Restore into a disposable database fails by hand | the file or your local server differ | run `verify` (it names the category); use a PostgreSQL major equal to the source |

**If the import succeeds but verification fails.** The import's own post-write check
(`post_import_verification_failed`) or the dry run afterwards shows a mismatch:

1. Do not restore a whole database and do not run more writes.
2. Run the dry run and note the counts. Rows are all `REVIEW` and invisible to learners, so there
   is no learner impact while you investigate.
3. If imported rows are wrong: targeted removal (`CONTENT_IMPORT_RUNBOOK.md` §4).
4. If pre-existing rows differ from the backup's digests: restore only those rows by id (above),
   after finding out what changed them.
5. Record what happened and do not repeat the import until the cause is known.

## 10. What is not protected

- The backup covers only the three tables. It does not protect users, progress, words, articles
  or anything else. Those need their own plan if they matter (a separate, explicitly approved
  piece of work, because it would put personal data in a backup).
- The backup is a point in time. Edits after it are not in it.
- The key is the single secret that protects the file. See §3 for how it is held and what to do if
  it leaks or is lost.
- The first real run may reveal a difference between your Supabase project and the test
  environment, such as a PostgreSQL major version. The tool then stops with a category, and nothing
  is uploaded.
