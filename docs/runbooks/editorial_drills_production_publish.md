# Runbook — publish the 30 reviewed Listen & Repeat drills in production

> **Status:** PENDING OWNER APPROVAL. Nothing here has been run against production.
> The Render service `vocabist-api-staging` connects to production Supabase; treat it as production.
> This runbook uses no credentials of its own: every secret comes from the protected GitHub
> environment `vocabist-production-db` or from an admin's own signed-in session.

## Production state (verified 2027-01-01 from workflow runs; see docs/EDITORIAL_PRODUCTION_RECONCILIATION.md)

- **Already stored:** the 1,032 original drafts were imported on 2026-12-15 (import run 49563185031, audit run 49579918237). All are REVIEW, and 0 are published.
- **The import is not needed:** steps 3–5 below apply only if a new dry run shows inserts. The expected plan is 0 inserts, 1,029 identical and 2 same-id-different (`lr-bit-beat`, `lr-bet-bat`).
- **Migration 042:** already applied (run 53163388906, after full backup 53162455446). Do not re-run it.
- **Publishing:** use `tools/editorial_drills_publish.py` instead of the curl loop below. It runs the same API calls, checks each id before writing, and verifies `/api/drills` afterwards.

## What is being published

Only the 30 drills in `backend/content_library/v2/editorial/listen_repeat_initial_review.json`
(counts: reviewed 30, approved 30, published 0). No other drill is published by this runbook.

```
lr-think lr-cat lr-hello-how-are-you lr-pen-pan lr-bad-bed lr-colonel lr-sit lr-i-would-like-a-coffee
lr-computer lr-are-you-ready lr-turn-off-the-lights lr-im-gonna-call-you-later lr-i-want-a-cup-of-coffee
lr-clothes lr-i-really-enjoyed-the-film-but-i-thought-it-was-a-b lr-i-need-to-go-home
lr-what-do-you-want-to-do-tonight lr-photograph lr-i-didnt-say-she-stole-the-money
lr-im-gonna-pick-up-some-groceries-after-work lr-measure lr-id-love-to-help-you-move-house-this-weekend-but-i
lr-we-need-to-finish-the-report-by-friday lr-id-love-to-help-but-i-have-a-meeting lr-turn-it-off-before-you-leave
lr-specific lr-i-was-going-to-call-you-earlier-but-my-phone-batte lr-i-completely-agree-with-your-point
lr-colleague lr-the-committee-will-announce-the-final-decision-tom
```

## Order (each step needs the previous one)

1. **Merge this PR into `main`.** `prod-content-v2.yml` and `prod-content-backup.yml` run only on
   `refs/heads/main`. The dataset (1,031 drills) and the pair-example validator live in this PR.
2. **Deploy the backend from that `main` commit** (owner). The publish gate
   (`content_v2.drill_readiness` → `records.validate_drill`) runs in the deployed API. Without this
   PR's validator deployed, the gate would not catch a pair example that lacks the second word.
3. **Backup:** run *Production content backup* (`prod-content-backup.yml`) with
   `confirm = create-content-backup` and `expected_project_sha256 = <64-hex SHA-256 of the project ref>`
   (`printf '%s' '<project-ref>' | sha256sum`). Keep the run id.
4. **Dry run (read-only):** run *Production content v2* with `stage = dryrun`, `kind = drills`,
   `expected_project_sha256` as above. Read the plan in the job summary.
5. **Import only if the plan shows inserts** (see "Reading the dry run" below): `stage = import`,
   `kind = drills`, `confirm = insert-drills-drafts`, `expected_counts = <the plan's insert count>`,
   `backup_verified = true`, `backup_run_id = <step 3 run id>`. Rows are written as REVIEW only.
6. **Audit (read-only):** `stage = audit`, `kind = drills`.
7. **Publish the 30 ledger IDs** as an admin (below).
8. **Verify** (below).

## Reading the dry run

`docs/TRACK_B_CONTENT_CORRECTIONS.md` says the earlier import already stored the 1,032 original
drills as REVIEW drafts. That statement has **not** been verified against the database here. Two cases:

| Production state | Expected dry-run plan | Action |
|---|---|---|
| Drills never imported | insert **1,031**, invalid 0 | import with `expected_counts = 1031` |
| The 1,032 originals already imported (what the docs say) | insert **0**, skip_identical **1,029**, "already stored with different content: same id" **2** (`lr-bit-beat`, `lr-bet-bat`) | **no import needed**; go to step 6 |

In the second case, note these rows:

- `lr-bit-beat` and `lr-bet-bat` stay in production with their **old** examples ("It is hot
  outside." / "The cat sat on a mat.", neither using the second word). The import never updates
  rows, and the `correct` stage can change only `stress`, `tip`, `pattern` and `sound` (not
  `examples`). They are REVIEW, so learners never see them. Once step 2 is deployed, the publish gate
  refuses them (`pair_example_missing_word`). They are **not** among the 30. Fix them later with an
  admin edit or a new correction type.
- `lr-ship-sheap` (corrupt duplicate of `lr-ship-sheep`) stays in production as REVIEW, because the
  import never deletes rows. Learners never see it. An admin should reject it:
  `POST /api/admin/content/drills/lr-ship-sheap/reject` with
  `{"reason": "Corrupt duplicate of lr-ship-sheep ('sheap' is not a word)."}`.

If the plan shows anything else (invalid > 0, conflicts on other ids), stop and investigate.

## Publishing (admin session, step 7)

Preferred, with checks and verification:

```bash
cd backend
export VOCABIST_ADMIN_TOKEN="<admin session token>"      # never on the command line or in logs
python tools/editorial_drills_publish.py plan --api "$API" --out plan.json            # read-only
python tools/editorial_drills_publish.py publish --api "$API" --confirm publish-reviewed-drills \
    --expect-count 30 --out publish.json
python tools/editorial_drills_publish.py reject-duplicate --api "$API" --confirm reject-lr-ship-sheap \
    --out reject.json                                      # separately approved
unset VOCABIST_ADMIN_TOKEN
```

The manual loop below does the same publish calls without the checks.

An admin signs in to the app as themselves. `ADMIN_EMAILS` / `ADMIN_USER_IDS` on the server
decide who is an admin. Use that session's bearer token. Never use a service-role key for this.

```bash
API="https://<production-api-host>"       # the deployed API; fill in, do not guess
TOKEN="<admin session token>"             # from the admin's own sign-in; do not paste into logs
IDS=$(python3 -c "import json;print(' '.join(e['id'] for e in json.load(open('backend/content_library/v2/editorial/listen_repeat_initial_review.json'))['entries']))")
for id in $IDS; do
  code=$(curl -s -o "/tmp/pub_$id.json" -w '%{http_code}' -X POST "$API/api/admin/content/drills/$id/publish" \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    -d '{"reviewed": true, "reason": "Initial editorial review 2027-01-01 (ledger listen-repeat-initial-2027-01-01)"}')
  echo "$id $code"
done
```

Expected: `200` for each of the 30 (`{"status": "unchanged"}` on a re-run). Stop on anything else:

- `400 Publish checks failed`: the stored row fails the gate. Read `readiness` in the response and do not force it.
- `404`: the row is not in the database; the import did not run or used another id.
- `409`: the row is not REVIEW (already archived, or in another state).
- `503 Needs migration 030 (PostgreSQL)`: the deployed API is not on the migration-030 tables; stop.

## Verification (step 8)

- Signed in as a normal learner: `GET $API/api/drills?limit=50` returns **exactly 30** items,
  all with ids from the list above.
- `GET $API/api/admin/content/drills` shows 30 PUBLISHED and the rest REVIEW.
- Re-run the audit stage (read-only): status counts 30 PUBLISHED, the rest REVIEW.
- On the Android preview build: Listening Drills shows the drills; a drill opens and plays with
  device speech (`CONTENT_AUDIO_TTS` stays False, so no generated audio is expected).

## Undo

There is no separate unpublish action. To withdraw a published drill, an admin rejects it, which
archives it (PUBLISHED → ARCHIVED, audited):
`POST /api/admin/content/drills/{id}/reject` with `{"reason": "..."}` (at least 3 characters). To
offer it again later: `POST /api/admin/content/drills/{id}/reopen` (ARCHIVED → REVIEW, with a
reason), then review and publish again. Nothing in this runbook deletes a row.
