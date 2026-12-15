# Track B release verification (15 Dec 2026)

This record separates three kinds of evidence:
- **Production:** guarded read-only workflow runs and public HTTP probes.
- **CI:** throwaway PostgreSQL databases.
- **Repository:** code inspection.

Nothing was published, re-imported, re-migrated or deleted.

## 1. Production database

**Migration 030** was applied in run 49506830316 (`M030_RESULT APPLIED`):
- 2 tables, both with RLS on, no policies, and service_role without DELETE;
- no drift.

It is still applied. Every later read-only run found both tables, the status functions and
`words.content_collection` with their reviewed types (the schema check of dry runs, imports and the audits
below).

Import runs and backups:

| Kind | Dry run | Backup | Import | Inserted | Skipped |
|---|---|---|---|---|---|
| Words | 49550049186 | 49551575288 | 49552566689 | 1,143 (602 / 347 / 194) | 9 (same id, existing drafts) |
| Listening | 49550412031 | 49553838956 | 49554256375 | 385 | 0 |
| Drills | 49550678460 | 49554867255 | 49563185031 | 1,032 | 0 |

The post-import audit (runs 49579918237 and 49580554254, read-only) found:
- all 2,560 records present, REVIEW, AI_GENERATED and unreviewed;
- every record stored exactly as written;
- exactly one matching import audit row per record and no other audit action;
- no missing required field, malformed JSON, broken topic reference, duplicate key or out-of-range answer.

Full table: `docs/TRACK_B_OPERATIONS_RUNBOOK.md`, "Post-import verification".

## 2. Content quality

Two passes:
- **Deterministic:** validators and heuristics over all 2,569 dataset records, which are the production rows as
  stored. Output: `docs/CONTENT_QA_TRACK_B.md`.
- **Semantic:** a seeded read of 36 words, 4 listening exercises (21 questions) and 24 drills.

| Kind | Records | Pass the validators | Critical (wrong guidance) | Warnings |
|---|---|---|---|---|
| Words | 1,143 imported | all | 0 | 2 non-base-form headwords, 1 non-idiom typed as idiom, about 7 CEFR levels too high, 45 phrasal verbs typed as expressions, 121 capitalised headwords |
| Listening | 385 | all | 0 | correct option is the uniquely longest in 61% of 1,911 questions (chance 32%); 99 "gist" questions ask for a detail |
| Drills | 1,032 | all | 9 (8 wrong stress markings, 1 wrong linking explanation) | 3 choice questions marked `rising`, 3 IPA with mixed accents, 2 IPA without a stress mark, 2 article-less examples |

**Critical** here means a record that teaches something wrong. Those records must be corrected or rejected before
publishing. None of them is visible to learners, because all are REVIEW. The specific proposals are in
`docs/TRACK_B_CONTENT_CORRECTIONS.md`.

**Audio:** no record has, or claims, an audio asset. Audio is generated on demand from the stored text.
- The Magpie EN-US voice was verified live in run 49378008341: 21 of 21 clips.
- Content audio is off unless `CONTENT_AUDIO_TTS=on`.
- Not exercised in production: no record is published, and enabling content audio is the owner's decision
  (storage risk: `docs/SPEECH_AND_AUDIO_TRACK_B.md`).

## 3. Admin review

Verified in CI, with the fake repository and the real PostgreSQL status functions; nothing was tested on the 2,560
production records:
- the list, detail and filters of `/api/admin/content/{kind}`;
- publish, which needs the review tick and passes the gate;
- reject, which needs a reason;
- pending-only bulk actions with a typed count;
- reviewer attribution;
- audit rows.

The post-import audit test publishes and archives through `set_*_status` and checks that the status and audit
history change.

Defects found and fixed (commit 223712c, with regression tests):
1. **Review Queue collection filter.** It ran over only the newest 1,000 REVIEW words, and production has 6,099,
   so many imported words could not be reached. It now filters in the database query.
2. **Admin words view.** It asked for all 1,152 ids in one request, which exceeded the URL length and the
   1,000-row max-rows cap. It now asks in chunks of 150.

Mobile admin screen `/admin/content` (Listening & drills): implemented. Admin web has no Track B pages; words
appear in its vocabulary review. This is documented, not built: it is a new feature, not a defect.

## 4. Learner API

Production probes (15:33 UTC):
- `/healthz` 200 and `/readyz` 200 (database true, NVIDIA configured, AI state on the database);
- `/api/listening`, `/api/drills`, `/api/expressions` and `/api/admin/content/drills` answer 401 without a
  session.

No learner session was created in production, because that would write a user. Authenticated behaviour comes from
CI:
- **Listening:** the list and detail serve PUBLISHED only. The transcript, audio, check and practised routes
  answer 404 for REVIEW, DRAFT or ARCHIVED records (new test `test_review_drafts_are_invisible_on_every_learner_route`).
- **Answers:** the answers, explanations and evidence only come back after checking.
- **Speaking:** a drill is assessed against the server's stored text.
- **Collections:** `/expressions?collection=` uses published words only.

So with 0 published Track B records, learners see empty lists, which is the intended state until editors publish.

Defect found and fixed: published words were read in one request. Once the Track B words are published (767 + 1,143
> 1,000), learners would have seen only the first 1,000. They are now read in keyset pages.

## 5. Mobile and admin apps

| Capability | Android app | Admin web |
|---|---|---|
| Listening list (search, type, level, load more, loading, empty, error) | yes (`app/listening`) | n/a |
| Listening exercise (play per turn, slower, replay, questions, check, transcript reveal) | yes | n/a |
| Drills list and detail (listen per part, slower, repeat counter, IPA labelled unchecked) | yes (`app/drills`) | n/a |
| Record and pronunciation feedback for a drill | yes, via the speaking screen; feedback only when an assessment provider is configured | n/a |
| Collection chips on expressions | yes | n/a |
| Review: listening and drills | mobile admin `/admin/content` | not implemented |
| Review: word collections | Review Queue (mobile admin and admin web) | yes (vocabulary review; collection filter API) |

The emulator smoke tests on 9839740 passed, and so did the frontend checks. Audio playback and recording on a
physical device were not tested in this session.

## 6. PR #13

- **Merge:** PR #13 was merged at 15:01:57 UTC as `3afadda`.
- **Render deployment:**
  - `dep-dcglcq6q1p3s73d8ke7g` of `3afadda` reported success at 15:03:31 UTC.
  - `dep-dcglpoo473hc73aq66vg` of `98f4b26` (documentation only on top of `3afadda`) reported success at 15:30:13.
  - The running API therefore has the PR #13 code.
  - `98f4b26` carried `[skip render]`. That deploy's trigger is not visible from GitHub; it was not started by this
    session.
- **Health:** `/readyz` reports database true and `ai_state` true.
- **Routing in code:** `vocabulary_generation` is Inkling 2 Mini → Lightning → Super VL, and `TASK_QUARANTINE` drops
  Bolt from the default chain, any override, a preferred model and every fallback (`docs/ai/PR13_FINAL_RELEASE_READINESS.md`
  §10).
- **Effective production routing and the Bolt call count:** read-only jobs-audit run 49581200291 is waiting for
  the owner's approval. A production 50-word generation test was not run, because it needs an admin session.

## 7. Closure pass (15 Dec 2026, 16:40–17:30 UTC)

### Deployment of the backend fixes

The latest Render deploy is still `dep-dcglpoo473hc73aq66vg` of `98f4b26` (15:30 UTC). The fixes are not
deployed:
- `223712c`: Review Queue collection filter, chunked id lookups and paged published words;
- `4f78c62`: correction stages and the `answer_length_cue` review flag.

**Why `98f4b26` was deployed although it carried `[skip render]`.** `render.yaml` sets `rootDir: backend`, so only
commits that change `backend/` start an automatic build. `98f4b26` changed only `docs/`, so an automatic deploy of
it is impossible. The record is therefore a manual deploy from the Render dashboard, which builds the branch head
(`98f4b26` at 15:29). `[skip render]` keeps working as intended for the backend commits since then: none of them
started a build.

No Render deploy hook or API key is available to this repository's workflows or to this session. Deploying `main`
is an owner action in the Render dashboard (Manual Deploy → latest commit).

Since `98f4b26`, the code on `main` changes:
- `backend/admin_routes.py`, `backend/db/*`, `backend/admin_content_v2.py`, `backend/content_pipeline/*` and the
  tools;
- no migration file (migration 030 hashes unchanged) and no new dependency.

Compatible with the applied schema: the collection filter uses `words.content_collection` (030), and the paged
read uses `id` order.

### Pending protected runs (owner approval in GitHub Actions)

| Run | What | Kind |
|---|---|---|
| 49581200291 | prod-db-migrations `jobs-audit` with the AI section (override, Bolt calls since PR #13, reservations) | read-only |
| 49598350754 | prod-content-v2 `correct` plan, drills, at 4f78c62 | cancelled 18:10 UTC before it started; superseded by the plan at the final data |
| 49612033592 | prod-content-v2 `correct` plan, drills, at 477c517 | read-only; queued behind 49581200291 |
| next | backup → `correct-apply` drills (24) → backup → `correct-apply` listening (18) → `audit` | writes REVIEW drafts only |

### What this session cannot do

| Item | Limitation |
|---|---|
| Production admin review checks after deploy | No admin session (an admin login is required, and creating one would write a user) |
| Authenticated learner API checks in production | No learner session, for the same reason |
| 50-word production generation test | Needs an admin session (`POST /api/admin/ai/jobs`) |
| Physical-device audio and recording | No hardware; automated and emulator tests only |

The CI evidence for these paths is in §3–§5.

### Status at 19:38 UTC

Run 49581200291 is still waiting for the required reviewer (`vocabl`) on `vocabist-production-db`. It is
approvable and has no wait timer. Every later production step is ordered after it:
- the Render deploy;
- the drills plan (49612033592);
- backups, `correct-apply` and the final audit.

Render still serves `98f4b26`. No production write happened in this pass.
