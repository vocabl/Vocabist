# Editorial content completion — drills, expressions, exams

Date: 2027-01-01. Branch: `feat/editorial-content-completion`.

## What was and was not verified

**No production database or admin session is available in this environment** (`SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY` are unset). The numbers below are **source-dataset** counts from
`backend/content_library/v2/*.jsonl` and `word_bank.json`, **not** live published counts. Do not
read them as production availability.

The repository's own runbook (`docs/CONTENT_EXPANSION_PHASE2.md`) says the production import
holds these records as pending-review drafts; publishing is a separate human action.

## Why Listening Drills are empty

The learner API (`/api/drills`) returns only rows whose status is `PUBLISHED` in
`public.pronunciation_drills`. The v2 dataset has **1,031 drills**, but every record is imported
as `REVIEW` (`meta.review_status = "REVIEW"`). There is no automatic publication. Unless a person
reviews and publishes them, `/api/drills` is empty.

## Listening drills prepared and reviewed in this change

`backend/content_library/v2/editorial/listen_repeat_initial_review.json` records a 30-drill initial
collection, with one row per drill: focus, level, text, tip, examples, context, checks and verdict.

- Reviewed: 30. Approved for publication: 30. Published: **0** (publication needs the admin
  endpoint with `{"reviewed": true}` and a production admin session; see below).
- Coverage: all 12 focus types; A1 5, A2 8, B1 7, B2 6, C1 4; everyday, practical, academic and
  professional contexts.
- Audio: **no asset claimed** (`audio.status = "not_generated"` on every record). The app uses
  device speech; server TTS is used only if `CONTENT_AUDIO_TTS` is enabled (it is not).
- The 30 pass `drill_readiness(..., reviewed=True)` and were published end-to-end in the
  in-process API test (`test_initial_reviewed_drill_collection_publishes_and_lists`): REVIEW first,
  learners see nothing, then `reviewed: true` publishes all 30 and `/api/drills` returns them.

### Quality defects found and blocked

The drill validator accepted three minimal-pair records whose examples did not use the pair
words (and one duplicate corrupt record). The dataset was corrected in this change (content
hashes and manifest regenerated; duplicate removed), and the validator now blocks the defect:


| id | defect |
|---|---|
| `lr-bit-beat` | "It is hot outside." teaches neither word |
| `lr-bet-bat` | "The cat sat on a mat." teaches neither word |
| `lr-ship-sheap` | "sheap" is a misspelling of "sheep" (duplicate; removed, correct `lr-ship-sheep` already existed) |

`content_pipeline/records.validate_drill` now rejects a minimal-pair drill unless every example
uses one of the pair and each word appears in some example. `lr-bit-beat` and `lr-bet-bat` were
corrected in place, and `lr-ship-sheap` (a corrupt duplicate of the valid `lr-ship-sheep`) was
removed in a reviewed commit with the manifest regenerated. All 1031 remaining drills validate.
Two other questionable records (`lr-cant-can` sound/tip, `lr-walk` `sound: /l/`) are excluded
from the initial collection and flagged for regeneration.

## Phrasal Verbs & Expressions (source data)

| Collection | Source records | Meta review status | Validator |
|---|---:|---|---:|
| phrasal_verbs | 195 | REVIEW | 195/195 valid |
| idioms_expressions | 350 | REVIEW | 350/350 valid |
| real_world_english | 607 | REVIEW | 607/607 valid |
| confused_words | 278 | REVIEW | 278/278 valid |

Published counts: **not verified** (no DB access). The expressions screen now distinguishes a
server error from an empty catalogue (fixed in PR #51) and shows only published records.

## Exam Preparation (source data)

Exam tags exist only in `word_bank.json` (opt-in `SEED_WORD_BANK` import, new rows go to REVIEW):
GRE 96, GMAT 86, TOEFL 210, IELTS 206 (SAT 102). v2 word collections carry no exam tags.
Published counts and readiness figures: **not verified** (no DB access). The readiness model
separates coverage, mastery and observed accuracy, labels unverified profiles, and server-side
subscription tests pass.

## What must happen to publish (exact steps)

Full owner runbook, with gates, dry-run interpretation and verification:
`docs/runbooks/editorial_drills_production_publish.md`.


1. Run the gated `prod-content-v2.yml` import with kind `drills` so the dataset rows exist as
   REVIEW (owner approval of the protected environment; this agent ran no production workflow).
2. An admin opens `/api/admin/content/drills?group=...`, reviews the 30 IDs in the ledger (and
   any others), then calls `POST /api/admin/content/drills/{id}/publish` with
   `{"reviewed": true}`.
3. `/api/drills` then returns published rows only. Pending rows are never shown.

## Evidence

- `verification/editorial/content_audit.json` — source counts, validation and audio audit.
- `verification/editorial/drills_api_response.json` — `/api/drills?limit=50` after the 30-drill
  REVIEW → PUBLISHED workflow in the in-process admin/learner API test (30 items).
- `verification/editorial/expressions_api_response.json` — `/api/expressions` showing published
  entries only; a REVIEW entry is excluded.
- `verification/editorial/screenshots/` — the real web app against the in-process API with the
  reviewed 30 drills published: drill list, drill detail, and Phrasal Verbs & Expressions.
  These are **simulated published content**, not production screenshots.
- `backend/content_library/v2/editorial/listen_repeat_initial_review.json` — per-drill review ledger.
- `backend/tests/test_content_v2_api.py` — publication workflow, pending/published separation,
  bad-example blocking, populated `/api/drills` after review.
