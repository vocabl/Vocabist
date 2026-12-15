# Track B operations runbook: migration 030, backup, dry run, import, review

This is the owner's sequence for putting the Track B content into production:

| Content | Records | Table |
|---|---|---|
| Real-world English | 607 | `words`, with `content_collection` set |
| Idioms and expressions | 350 | `words`, with `content_collection` set |
| Phrasal verbs | 195 | `words`, with `content_collection` set |
| Listening exercises | 385 | `listening_exercises` |
| Listen and Repeat drills | 1,032 | `pronunciation_drills` |

Every step that touches production is a manual workflow run behind the protected environment
`vocabist-production-db`. The agent ran none of them.

Imported rows arrive as **REVIEW** (pending review) with provenance `AI_GENERATED`. Learners never
see them until an editor publishes each one after reviewing it.

Related documents:
- `docs/INDEPENDENT_CONTENT_BACKUP_RUNBOOK.md`: the backup format, keys and recovery.
- `docs/CONTENT_IMPORT_RUNBOOK.md`: the v1 situations and comparisons import.
- `docs/CONTENT_QA_TRACK_B.md`: the QA of every record.
- `docs/SPEECH_AND_AUDIO_TRACK_B.md`: how audio is produced, its limits and its cost.

## 0. Before you start

- Work from `main` at or after the commit that added this runbook.
- Have the production project ref ready and compute its hash:
  `printf '%s' '<ref>' | sha256sum`. The expected value starts with `37c182885dce`.
  - **Production content v2 and Production content backup need all 64 hex characters**, for the
    dry run as well as the import. Both workflows reject anything else before they read
    production. Production content v2 also marks the input as required and names the mistake
    when it is given the 12-character fingerprint.
  - **Production database migrations** (`expect_fingerprint`) takes the 12-character fingerprint
    that `ai-audit` prints. The two values are not interchangeable.
- Be ready to approve the environment `vocabist-production-db` once per job.
- Do not run two of these workflows at the same time. They share the concurrency group
  `vocabist-production-db`, so a second run waits for the first.

## 1. Migration 030 (schema only, no content)

Migration 030 makes three additive changes:
- adds the nullable column `words.content_collection` (with a CHECK on the three values);
- creates `listening_exercises` and `pronunciation_drills` with the scenario lifecycle: RLS on with
  no policies, `service_role` limited to SELECT, INSERT and UPDATE, and status functions
  `set_listening_status` and `set_drill_status` that write the audit log;
- changes no existing row.

Steps:
1. **Actions → Production database migrations**, stage `ai-audit`. This is read-only. Copy the
   12-hex project fingerprint it prints.
2. Run the same workflow again with:
   - stage `m030`
   - confirm `apply-030`
   - expect_fingerprint: the value from step 1

   The stage checks:
   - the reviewed SHA-256 of `030_content_collections_listening_drills.sql`;
   - the project fingerprint;
   - that migrations 001-024 are all applied;
   - the objects after applying;
   - a functional check inside a transaction that is rolled back;
   - no drift.

   A second run reports `ALREADY_APPLIED` and changes nothing.
3. Expected result line: `M030_RESULT APPLIED`.

Rollback (only while both new tables are empty): `backend/migrations/proposed/030_..._rollback.sql`.
It refuses to run while any row exists.

## 2. A new independent backup before each import

The rule is: always create and verify a new backup before a new production import. Repeat this
step before each of the three imports in §4.

**Actions → Production content backup**, with:
- confirm `create-content-backup`
- expected_project_sha256: the 64-hex hash from §0

Format `vocabist-content-backup/2` covers:
- scenarios, word_comparisons, content_audit_log, topics and words;
- after migration 030, also listening_exercises and pronunciation_drills;
- their functions and the `pg_trgm` extension.

The job restores the backup into a disposable PostgreSQL 17 and compares it with production
before it succeeds. Note the run id. The import refuses a backup that does not cover the tables
it writes.

## 3. Dry runs (read-only)

Run **Actions → Production content v2** three times, with stage `dryrun` and kind `words`, then
`listening`, then `drills`. Each run needs expected_project_sha256: the full 64-hex SHA-256
from §0, not the 12-hex fingerprint.

Each run proves its session is read-only and checks the schema and RLS. It then prints the plan
per category: insert, skip_identical, skip_existing, duplicate and invalid.

Expected plan on a production database without Track B rows:

| kind | insert | expected_counts input |
|---|---|---|
| words | 607 / 350 / 195 | `real_world_english=607,idioms_expressions=350,phrasal_verbs=195` |
| listening | 385 | `385` |
| drills | 1032 | `1032` |

The production dry run is authoritative. For example, an existing production word with the same
canonical key is skipped, and the words counts then go down. Use the numbers the dry run prints.

## 4. Imports (writes REVIEW drafts only)

For each kind, in this order: words, listening, drills.

1. Create and verify a new backup (§2) and note its run id.
2. Run **Production content v2** with:
   - stage `import` and the kind;
   - confirm `insert-<kind>-drafts` (for example `insert-words-drafts`);
   - expected_project_sha256;
   - expected_counts: from that kind's dry run;
   - backup_verified: ticked;
   - backup_run_id: the run id from step 1;
   - backup_max_age_hours: `24`.
3. Approve `backup-gate`, then the import job.
4. Expected result:
   - one transaction;
   - inserted rows equal to expected_counts;
   - one audit row each;
   - a read-only verification afterwards.

   A repeated run reports `already_imported_nothing_written`.

The import never updates, deletes or publishes, and it touches no learner table.

## 5. Review and publish (editors)

- **Listening and drills:** Admin → **Listening & drills** (`/admin/content` in the app).
  - Filter by status, genre or focus, level, and validation flag.
  - Read the learner preview, the answers with evidence, and the generation details.
  - Tick "I reviewed this", then Publish. Reject requires a reason.
  - Bulk actions apply only to rows awaiting review and need the selection count typed in.
- **Word collections:** the Review Queue (`/admin/review`) publishes words, as before. The API
  filter `GET /api/admin/vocabulary/review?collection=…` narrows the queue to one collection.
- Use `docs/CONTENT_QA_TRACK_B.md` as the checklist:
  - flags such as `regional_usage_claim`, `ipa_needs_expert_check` and
    `pronunciation_detail_needs_expert_check`;
  - the drills, which had no NVIDIA pre-check.

Learners see a record only after it is published. Listening screens show the transcript after the
learner answers or chooses to reveal it.

## 6. Audio (optional, after review)

Content audio is off by default. While it is off, the app uses the phone's own voice.

1. Optional: run **Actions → Audio benchmark** (manual, at most 40 calls) and listen to the
   uploaded clips.
2. To switch generated audio on, set `CONTENT_AUDIO_TTS=on` on the API service.
   - This is a Render environment change, which only the owner makes.
   - Audio is then generated on demand per clip and cached by text.
   - Per-user limits are 60 clips an hour (free) and 240 (pro).
3. **Storage warning.** Cached clips are WAV bytes in the production database (`tts_cache`), and
   Supabase Free allows 500 MB. All Track B audio would be about 1.0 GB. Read
   `docs/SPEECH_AND_AUDIO_TRACK_B.md` ("Storage risk") before switching audio on, and watch the
   table size while it is on.

## 7. If something goes wrong

- **A gate stops a workflow:** nothing was written. Read the stop reason in the job log.
- **Wrong content was imported:** it is still pending review and invisible to learners. Reject it
  in the admin with a reason (bulk reject works for listening and drills; words are rejected in the
  Review Queue).
- **Never TRUNCATE or DELETE `words`.** Learner progress and saved words reference it, and a
  delete cascades into learner data.
- **Whole-table recovery:** follow `docs/INDEPENDENT_CONTENT_BACKUP_RUNBOOK.md` §9. It restores into
  a disposable database first and is never pointed at production without a separate decision.

## Production record (15 Dec 2026)

Project fingerprint `37c182885dce` in every run. All runs on `main`; evidence is in each run's log and
step summary (aggregates only), and in the backup artifacts' `manifest.public.json`.

| Step | Run | Commit | Result |
|---|---|---|---|
| Migration 030 | 49506830316 | 7511095 | `M030_RESULT APPLIED`; 2 tables RLS, no policies, service_role without DELETE; 0 rows; no drift |
| Dry run words | 49550049186 | f71ba5c | `dry_run_ok`; insert 1,143 (602 / 347 / 194), skip_existing 9 (5 / 3 / 1), 0 duplicate, 0 invalid |
| Dry run listening | 49550412031 | f71ba5c | `dry_run_ok`; insert 385 |
| Dry run drills | 49550678460 | f71ba5c | `dry_run_ok`; insert 1,032 |
| Backup before words | 49551575288 | f71ba5c | format 2, restore rehearsal passed; words 5,726, audit 1,117 |
| Import words | 49552566689 | f71ba5c | backup gate verified 49551575288; `imported`, 1,143 rows as written, previously stored rows unchanged |
| Backup before listening | 49553838956 | f71ba5c | format 2, passed; words 6,869 (+1,143), audit 2,260 (+1,143) |
| Import listening | 49554256375 | f71ba5c | backup gate verified 49553838956; `imported`, 385 rows |
| Backup before drills | 49554867255 | f71ba5c | format 2, passed; listening 385, drills 0, audit 2,645 (+385) |
| Import drills, attempt 1 | 49555394391 | f71ba5c | backup gate failed installing the PostgreSQL client (packages.microsoft.com 403); import job skipped, nothing written |
| Import drills, attempt 2 | 49555969850 | f71ba5c | stuck in queue for 40 minutes; cancelled before any job started |
| Import drills, attempt 3 | 49563185031 | 15fbc34 | **waiting for environment approval** (see below) |

The 9 skipped words already exist in production under the same canonical key with different
content; the import never overwrites, so they keep their current content and no collection.

All imported rows are REVIEW, provenance AI_GENERATED, `reviewed_by` NULL: nothing was published.

Drills: run 49563185031 waits on `vocabist-production-db`. The earlier runs were approved by the agent on
the owner's instruction; this approval returned HTTP 403, so it needs the owner's approval in the
Actions UI. Backup 49554867255 stays valid until 15 Dec 13:49 UTC + 24 h; its version check holds
for 15fbc34 (no migration, dataset or tool change since f71ba5c). If it expires, make a new backup and
dispatch a new import; do not reuse older backups.
