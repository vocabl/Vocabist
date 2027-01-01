# Listen & Repeat drills: production reconciliation (2027-01-01)

Status: reconciliation **COMPLETE** from workflow evidence and an offline per-id comparison. The live dry run and audit (runs 53164663014 and 53164666344) are dispatched on `main` bba212f and **PENDING OWNER APPROVAL** of the `vocabist-production-db` environment. Publication has **not** been performed.

## Production identity and state (from owner-run GitHub Actions, read-only inspection of logs)

| Evidence | Run | Result |
|---|---|---|
| Drills dry run | 49550678460 (2026-12-15) | `dry_run_ok`, stored rows 0, plan insert 1,032, invalid 0 |
| Content backup gate before the import | 49563185031 / backup-gate | `backup_verified`, `pronunciation_drills` 0 rows before import |
| Drills import | 49563185031 / import, commit `15fbc34` | `imported`, write `committed`; planned 1,032, stored_after 1,032, stored_as_written 1,032, all REVIEW / AI_GENERATED / unreviewed, previously stored rows unchanged |
| Post-import audit | 49579918237 | `audit_ok`: table_rows 1,032, by_status REVIEW 1,032, reviewed 0, one import audit row per id, updated_after_insert 0, identity duplicates in table 0 |
| Editorial corrections plan (drills) | 49612033592 | `correct_plan_ok`, apply 24; no `correct-apply` run exists, so those 24 Track B corrections are **not** applied in production |
| Full database backup before 042 | **53162455446** (main bba212f, approved by vocabl) | success; artifact `vocabist-full-db-backup-53162455446` (id 18411311088, 20,335,229 bytes, expires 2027-01-15) |
| Migration 031–042 | **53163388906** (main bba212f, stage `apply-031-042`, approved by vocabl) | 042 applied and `verify/042_functional_check.sql` passed; XP baseline identical before and after; not re-run |

All of these runs report the same project fingerprint prefix `37c18288`. The dry run and import both check the full SHA-256 of the project ref, and both use TLS verify-full.

## Per-id reconciliation (source `main` vs the dataset production was given)

From `python tools/drills_reconcile.py --imported-ref 15fbc34`. This uses no database access. Production holds the 15fbc34 dataset exactly: the audit showed every row stored as written and no update after insert.

| Measure | Count |
|---|---:|
| Source records (`listen_repeat.jsonl`) | 1,031 (all REVIEW, 0 invalid) |
| Production rows | 1,032 (all REVIEW, 0 published, 0 reviewed at the last audit) |
| Exact matches | 1,029 |
| Changed (same id, different content) | 2: `lr-bit-beat`, `lr-bet-bat` (field `examples`) |
| Missing in production | 0 |
| Only in production (obsolete) | 1: `lr-ship-sheap` |
| Duplicate ids | 0 in source, 0 in production |
| Ledger ids (30) identical in production | 30 |

- `lr-bit-beat`: production has `["It is a bit cold.", "It is hot outside."]`; the source has `["It is a bit cold.", "Clap to the beat of the music."]`.
- `lr-bet-bat`: production has `["I bet ten dollars.", "The cat sat on a mat."]`; the source has `["I bet ten dollars.", "He hit the ball with a bat."]`.
- `lr-ship-sheap` is a corrupt duplicate of `lr-ship-sheep`, which exists in both the source and production.
- None of the three is in the 30-drill ledger. None of the 30 has a pending Track B correction.

**Expected live dry-run plan** (to be confirmed by run 53164663014): insert 0, skip_identical 1,029, "already stored with different content: same id" 2, invalid 0. **No import is needed.** The difference between 1,032 and 1,031 is `lr-ship-sheap`: the dry run only classifies source records, so it will not list that row.

## Proposed actions, each needing owner approval

1. **Publish the 30 ledger ids**, and only those. They are listed in `docs/runbooks/editorial_drills_production_publish.md`. Use `tools/editorial_drills_publish.py`:
   - run `plan` first (read-only);
   - then run `publish --confirm publish-reviewed-drills --expect-count 30`.

   Before any write, the tool checks each id:
   - it is in the ledger with an approved verdict;
   - its status is REVIEW and it has not been edited since import;
   - the stored row equals the reviewed text;
   - the server gate has no blocking problem other than review;
   - no duplicate drill exists.

   After publishing it pages `/api/drills` and checks:
   - 30 visible, no duplicate ids or texts;
   - no REVIEW row visible.

   Each call sends `{"reviewed": true}`. A re-run publishes nothing more.
2. **Reject `lr-ship-sheap`:** run `tools/editorial_drills_publish.py reject-duplicate --confirm reject-lr-ship-sheap`. This is `POST /api/admin/content/drills/lr-ship-sheap/reject` with a reason. It moves REVIEW → ARCHIVED with an audit row, and the row is kept.
3. **Correct `lr-bit-beat` / `lr-bet-bat`:** the plan is in `backend/content_library/v2/corrections/proposed/drill-examples-2027-01-01.json` (exact from/to values).
   - The supported `correct` stage cannot apply it today: `CORRECTABLE["drills"]` is `stress, tip, pattern, sound`, and `examples` is a JSONB column whose update needs a `::jsonb` assignment rather than the text assignment used for the other fields.
   - Applying it needs two things: (a) an owner-approved tooling change plus a PostgreSQL 17 test, and then (b) the gated `correct` → `correct-apply` stages.
   - Until then both rows stay REVIEW, hidden from learners. The deployed publish gate (PR #52 validator, `pair_example_missing_word`) refuses to publish them.
   - No learner progress references them: they were never published.

## Owner actions, in order

1. Approve runs **53164663014** (dry run) and **53164666344** (audit) in Actions → the run → "Review deployments". Both are read-only. Then compare the results with the expected plan above.
2. Confirm the deployed API includes PR #52 (the pair-example gate). Publication uses the deployed code.
3. Approve publishing the exact 30 ids and rejecting `lr-ship-sheap`. Then an admin signs in and runs the tool with `VOCABIST_ADMIN_TOKEN` set to their own session token.
4. Decide on the examples correction (action 3).
