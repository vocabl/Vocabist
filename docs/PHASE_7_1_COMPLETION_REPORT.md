# Phase 7.1 completion report

Release validation, NVIDIA content intelligence, review queue and a fresh Android APK.
All work is on `main`. Nothing was deployed to Render, no production migration was run, and
no production provider setting was changed.

## 1. Starting commit

The starting commit was `b2a2310` ("docs: Phase 7 completion report"), with a clean tree,
`main` level with `origin/main`, and migrations up to 023.

I re-checked Phase 7 instead of relying on its report:

- **Content batches:** the counts were confirmed (251 words, 22 expressions, 6 articles,
  8 scenarios).
- **Import routes, provider readiness and `/api/capabilities`:** exercised end to end against
  a real API and PostgreSQL stack (section 8).
- **NVIDIA:** reached through the single AI Gateway (`ai/gateway.py`, `ai/router.py`,
  `ai/providers/nvidia.py`). Readiness is decided by `NVIDIA_API_KEY` on the backend.

Bugs found that Phase 7 had not caught:

- **Seeding an empty PostgreSQL database failed.** `seed_content` inserted words before
  topics, which broke the `words.topic` foreign key. Production was migrated, not seeded, so
  it never hit this.
- **Importing any word failed on a database built from the migrations.** `ingest_word` calls
  the RPC `find_words_with_relation_headword`, and no migration in the repository creates
  it.
- **Photo capture without NVIDIA returned 502 "temporarily unavailable"** instead of an honest
  "not configured".
- **An AI-assisted word could not be edited after publishing.** The edit gate always failed
  on `AI_NOT_REVIEWED`.

All four are fixed (section 2).

## 2. Changes

### Backend

- **NVIDIA editorial pre-review** (`ai/tasks/content_review.py`, new gateway task
  `content_review`):
  - 15 checks: 13 decided by the model and 2 by deterministic rules (duplicates and
    near-duplicates, circular relations).
  - Validated, structured results; outcome rules; minimal payloads.
  - The model is told not to invent IPA, etymology, citations or regional facts.
- **Storage, migration 024** (`content_prereviews`):
  - stored apart from the content, one row per item, content hash and prompt version
  - RLS on, `service_role` can only SELECT and INSERT, client roles have no access
  - repository methods added in `db/base.py` and `db/supabase_repo.py`
- **Admin routes** (`admin_prereview.py`):
  - `GET /api/admin/prereview/status`
  - `POST /api/admin/prereview/run`: resumable; skips unchanged items; stops after two
    provider failures; stores nothing for a failed item
  - `GET /api/admin/prereview` (list) and `GET /api/admin/prereview/{kind}/{id}` (original
    and suggestions side by side)
  - `POST /api/admin/prereview/word/{id}/accept`: the audited edit, only while the word is in
    REVIEW and only for the current content hash. It never approves or publishes.
- **Phase 5/6 provenance corrected** (section 7).
- **Bug fixes:**
  - topics and exams are now seeded before words
  - when the RPC is missing (PGRST202), the relation lookup falls back to a JSONB
    containment query
  - photo capture returns 503 "not configured" without NVIDIA
  - editing an already-published word counts as a person's review, so AI-assisted words can
    be corrected after publishing; every other check still applies
  - the `clarify` definition no longer duplicates `explain`, a finding of the new rule checks
- **Tools:**
  - `tools/nvidia_prereview.py`: repository batches, no database, resumable, dry-run mode,
    Markdown report
  - `tools/correct_phase6_provenance.py`: dry run by default, `--apply`, audited, idempotent

### App

- New screen Admin → **NVIDIA pre-review**. It lists results by content type, shows checks,
  issues and items to verify, shows each suggestion next to the original text, and has
  "Use this (as an edit)" for words in review. It has no publish action.
- The Review Queue has an "NVIDIA pre-review" link on each word.

### CI

- **Backend `e2e-api` job:** builds a throwaway stack (PostgreSQL with migrations 001–024,
  PostgREST at `/rest/v1`, the real API with `DB_BACKEND=supabase`). It runs 82 API checks
  without providers, verifies the provenance-correction tool, then runs 17 checks against a
  local NVIDIA stand-in.
- **Emulator workflow:**
  - production-configuration smoke test
  - an end-to-end build pointed at that stack
  - authenticated UI checks: 19 without providers, 2 with the stand-in, 7 as admin
- **APK workflow:** a new `install` job that installs the artifact on an emulator.
- **New workflow "NVIDIA content pre-review (repository batches)":** needs the
  `NVIDIA_API_KEY` secret. Without it, it runs only the rules-only check.

## 3. NVIDIA provider status and evidence

The integration is in the backend, and readiness follows the backend configuration:

- **`/api/capabilities`** turns `ai_coach`, `translation`, `visual_capture_ai` and the others
  on only when `NVIDIA_API_KEY` is set.
- **The admin readiness view** names the missing settings and never their values.

Tested with a mocked NVIDIA HTTP endpoint in `test_content_review.py` and
`test_ai_coach_api.py`:

| Case | AI Coach | Pre-review |
|---|---|---|
| Configured | answers, then caches | stores a result |
| Key missing | 503, no call made | 503, no call made |
| HTTP 401 | 502 | — |
| HTTP 429 | 502 | fails, stores nothing |
| HTTP 5xx | 502 | fails, stores nothing |
| Timeout | 502 | fails, stores nothing |
| Invalid JSON | 502 | falls back to the next model, or fails |
| Wrong shape | 502 | fails, stores nothing |

In every case nothing is stored or counted, and no key appears in a response.

**Real NVIDIA was not called in this phase.** The GitHub repository has no `NVIDIA_API_KEY`
secret, the sandbox has no internet access, and the Render backend is not deployed with
Phase 7.1.

## 4. Content batch counts (verified)

- **Phase 7 words:** 251 (A1 51, A2 50, B1 75, B2 50, C1 15, C2 10).
- **Phase 7 expressions:** 22 (10 phrasal verbs, 6 idioms, 6 expressions).
- **Phase 7 articles:** 6, one per level.
- **Phase 7 scenarios:** 8.
- **Phase 5/6 content:** 20 expressions, 6 comparisons, 12 scenarios.
- **Pre-review total:** 325 items.

## 5. Pre-review results

**Rules-only, all 325 items:** the first run flagged 2 items needing correction (`clarify` and
`explain` had near-identical definitions). After the fix, all 325 are ready for human review,
and none is blocked other than by `AI_NOT_REVIEWED`.

**AI checks:** not run (section 3). Instructions are in `docs/NVIDIA_CONTENT_REVIEW_REPORT.md`.

## 6. Items requiring human review

All of them: 273 words and expressions, 6 articles and 8 scenarios from Phase 7, plus the
38 Phase 5/6 items. Nothing is approved or published. There is no new status:

| Stage | Represented by |
|---|---|
| AI_GENERATED | provenance |
| NVIDIA_PRE_REVIEWED | a stored pre-review for the current content |
| HUMAN_REVIEW_REQUIRED | status REVIEW |
| HUMAN_APPROVED, then PUBLISHED | "I reviewed this" plus publish |

## 7. Phase 6 provenance correction

**Evidence:** `git log` shows that `expression_content.py` (commit 707dbf5, Phase 6) and
`scenario_content.py` (commit 5f055bb, Phase 5) were added by "Kiro Agent", the AI assistant.

**Affected records:**

- 20 expressions (words): give up, carry on, look after, run into, put off, bring up,
  turn down, set up, figure out, get along, come across, look forward to, on the same page,
  break the ice, a piece of cake, call it a day, under the weather, it's up to you,
  no worries, keep in mind
- 6 comparisons: borrow/lend, say/tell, affect/effect, bring/take, during/while, make/do
- 12 scenarios from `scenario_content.SCENARIOS`

**Changes in the repository:**

- Both files declare `PROVENANCE = "AI_GENERATED"`, and their docstrings no longer say "not
  AI-generated".
- The three import routes store AI_GENERATED, so these items now need "I reviewed this" to
  publish. The tests were updated to require that.
- The content audit, `docs/PHRASAL_VERBS_AND_EXPRESSIONS.md`, `docs/CONTENT_QUALITY.md` and
  `docs/CONTENT_READINESS.md` were corrected.

**Existing databases:** run `tools/correct_phase6_provenance.py`.

- It changes only rows that are exactly CURATED, and only the provenance column.
- Status, content, the reviewer fields and learner data are untouched, so a published item
  stays published.
- Each change is audited (`provenance_correct`). A second run changes nothing.
- Verified in CI on the e2e database: 6 rows corrected, statuses unchanged, 6 audit rows,
  second run 0 changes. **It was not run against production.**

**Not changed:** `seed_data.py` was created by "emergent-agent-e1", also an AI agent. The
20 seed words and 11 seed articles remain CURATED and published. The record does not show
which parts a person reviewed, so this is for you to decide (section 14).

## 8. Feature validation

Details are in `docs/PHASE_7_1_MOBILE_VALIDATION.md`. The final run is
[Android emulator smoke test, run 47890138308](https://github.com/vocabl/Vocabist/actions/runs/47890138308),
on `4bc9f21`, the last commit with code, test or build-script changes. The re-run on the final
reports commit is in `docs/PHASE_7_1_FINAL_RELEASE_HANDOVER.md`.

| Test | Result |
|---|---|
| API end to end, without providers | 82/82 passed |
| API end to end, with the NVIDIA stand-in | 17/17 passed |
| Android UI, without providers | 19/19 passed |
| Android UI, with the stand-in | 2/2 passed |
| Android UI, admin | 7/7 passed |
| **Phone-screen checks in total** | **28/28 passed** |
| Extra terminate-and-relaunch cycles (diagnostic) | 5/5 signed in, no crash reports |
| Production-configuration launch smoke | passed |

The failed restart check on `dc946a1` was investigated. It was a native crash of the app's
JavaScript engine (Hermes, `libhermesvm.so`) about 0.3 s after start, **not** a problem with
the restart command. The UI driver now relaunches with the same `am start` command as the
smoke test. It verifies that the process was terminated, requires the signed-in tab bar
after relaunch, and fails on any crash report. The crash did not recur in the 8 cold starts
on each of `340cdc7`, `0c07a03` and `4bc9f21` (24 in total). It remains an open, intermittent
defect with no known root cause (section 13).

All 24 requested items were exercised at the API level, the UI level or both. The validation
document lists the parts that were not covered, such as answering practice questions through
the UI, offline mode and a physical device.

## 9. Learning integrity

On real PostgreSQL and the real API (e2e):

- XP comes only from answers scored by the server.
- A repeated attempt id is not applied twice.
- The streak is recorded, and the FSRS review queue and slipping words load.
- An unfinished session is visible from another sign-in and resumes with its answered item.
- The learner's XP, streak, mastery, review queue, saved words and preferences are identical
  before and after:
  - importing all batches
  - running pre-reviews
  - accepting a suggestion
  - correcting provenance

The in-process tests make the same checks: progress, XP, events, saved words and profile are
unchanged by pre-review, and progress is unchanged by the provenance tool. The existing
FSRS-6, session, plan, path and continuity suites all pass (805 backend tests), along with
132 PostgreSQL tests.

## 10. Security

- **Server-side admin checks:** learners get 403 and anonymous callers 401 on admin,
  import-batch, publish and pre-review routes. Tested in process and end to end.
- **No secrets returned:** none in `/api/capabilities`, the readiness view, pre-review results
  or the admin screens. Tests set fake keys and search the responses for them.
- **The key stays in the header:** the stand-in confirmed that every provider call carried
  the key only in the request header.
- **Minimal data sent to the provider:** only content fields. Tests check that the prompt
  contains no email, user or admin ids.
- **Migration 024:** RLS on, client roles have no grants, `service_role` can only SELECT and
  INSERT. Added to the RLS baseline test.
- **Unchanged:** no audio, transcripts or tokens are logged or stored.
- **Secret scan:** passed on every commit.
- **Test values:** the only key-like strings are local placeholders (`e2e-stub-key-not-real`,
  `test-key-not-real...`), marked or named as such.

## 11. Android build and emulator

[Android preview APK (arm64), run 47890138309](https://github.com/vocabl/Vocabist/actions/runs/47890138309),
from source commit `4bc9f21`:

| Check | Result |
|---|---|
| arm64 release APK build | passed |
| `verify-apk.sh` (signature, package id, versions, arm64-only, permissions, API URL, embedded build id `4bc9f21`, dev-server IP pinned, no dependency-info block, no secrets) | all checks passed |
| Artifact SHA-256 equals the build report | yes |
| Install on an x86_64 API 34 emulator | `Success`, registered as `primaryCpuAbi=arm64-v8a` (first attempt) |
| Launch of the arm64 APK | **not validated.** On the x86_64 image React Native's SoLoader looks for `lib/x86_64` (`SoLoaderDSONotFoundError`). No ARM64 emulator or phone was available, so the arm64 APK has not been started anywhere |
| x86_64 builds of the same code | launched on the emulator: production smoke and 28/28 authenticated checks passed (section 8) |

Details are in `docs/PHASE_7_1_APK_BUILD.md`.

## 12. APK artifact

| Field | Value |
|---|---|
| Location | run 47890138309 → artifact `vocabist-preview-arm64` (APK + `build-report.txt`, available until 2027-01-06) |
| File size | 51,098,388 bytes |
| SHA-256 | `2a3d6373686b86f4147f098a8b3ae17593460d36f51adaad63812d848a61dd96` |
| Architecture | arm64-v8a |
| Build type | release, debug-signed (signer SHA-256 `fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c`) |
| Application id | `com.vocabist.app` 1.0.0 (1) |
| API | `https://vocabist-api-staging.onrender.com` |
| Source commit (embedded) | `4bc9f21` |

Commits after `4bc9f21` change only `docs/`. The build id is the last commit that changed
anything outside `docs/`, so an APK built at the final reports commit uses the same source
and embeds the same id, `4bc9f21`.

Earlier attempts were not byte-reproducible: first the build machine's IP was written into
the resources, then a per-build encrypted dependency-info block was added. Both are fixed
(`0c07a03`, `4bc9f21`); `docs/PHASE_7_1_APK_BUILD.md` has the details. The rebuild at the
final commit, its checksum comparison and the final emulator run are in
`docs/PHASE_7_1_FINAL_RELEASE_HANDOVER.md`.

## 13. Limitations

- No real NVIDIA pre-review has been run, so there are no model findings on the content.
- The physical device, real NVIDIA, Azure, purchases, Google sign-in and email were not
  validated.
- The arm64 APK's launch has not been validated on any ARM64 device or emulator. Only its
  installation is verified (section 11).
- **Intermittent native crash at cold start (open defect).** Hermes (`libhermesvm.so`)
  crashed once, about 0.3 s after the JavaScript bundle started, in 1 of the 4 cold starts of
  the end-to-end build on `dc946a1`. It has not recurred since, including 8 cold starts on
  `340cdc7`, 8 on `0c07a03` and 8 on `4bc9f21`. It has been seen only on the x86_64 emulator, and its root cause is unknown. The
  run did not capture the signal and top frames; the e2e workflow now saves full crash
  reports (`smoke/crash-*.txt`) if it happens again. **It is not fixed**: no root cause was
  found and nothing was changed to address it, so the clean runs since only show it is rare
  on the emulator. Recommended: repeated cold-start testing on a physical ARM64 phone.
- No UI test answers practice questions, picks a PDF, takes a photo or runs offline.
- Learners see newly published words after up to 60 seconds (the published-word cache).
- Pre-review accepts suggestions only for words. Suggestions for articles, scenarios and
  comparisons are shown for manual editing.
- `find_words_with_relation_headword` exists in no migration. Check whether production has
  it. Without it the code now falls back, but the RPC is faster.
- The Phase 7 seed provenance question is unresolved (section 7).

## 14. Manual steps for you

1. **Optional, before NVIDIA review in CI:** add the GitHub secret `NVIDIA_API_KEY` and run
   Actions → "NVIDIA content pre-review (repository batches)". Read the `nvidia-prereview`
   artifact's report.
2. **On the intended database** (test or staging first), in this order:
   1. Back it up.
   2. Apply migrations 010–019 and 021–023 if they are not applied yet, then
      `024_content_prereviews.sql`.
   3. Deploy the API.
   4. Apply 020 after the API is live (see `docs/SECURITY_RELEASE_CHECKLIST.md`).
3. **On that database**, run `python backend/tools/correct_phase6_provenance.py` (dry run),
   check the list, then run it again with `--apply`.
4. **Import** the batches from Admin → Review Queue → "Import Phase 7 content batches".
5. **Pre-review** from Admin → NVIDIA pre-review, one content type at a time, until nothing
   is left.
6. **Review each item yourself:** meaning, examples, level, collocations and regional notes.
   Accept or edit suggestions, then tick "I reviewed this" and publish.
7. **Decide on the seed words and articles** (section 7).
8. **Install the APK on a phone** and walk through the flows in
   `docs/PHASE_7_1_MOBILE_VALIDATION.md`. Note that the APK talks to the production API,
   which does not have Phase 7.1 until you deploy it. Cold-start the app on the phone several
   times (force-stop and reopen) and report any crash: the Hermes crash in section 13 has
   only been tested on an x86_64 emulator.

## 15. Commits

| Commit | What |
|---|---|
| `ac9634f` | Pre-review (migration 024), provenance correction, e2e stack and tests, APK install job, admin screen |
| `71948fe` | Seed topics and exams before words (foreign key) |
| `847a600` | e2e accounts use example.com |
| `307fa92` | Relation lookup falls back when the RPC is missing; e2e session attempt ids |
| `5d0b752` | Photo capture returns 503 "not configured" without NVIDIA; e2e waits for the published-word cache |
| `9cbb0d3` | The provenance check uses Phase 5 scenario ids |
| `9de9d77`, `95f8116` | UI driver: keyboard, swipes, tap targets, evidence names |
| `cfeab7e`, `985e68d` | arm64 install check and logcat on failure |
| `6d90036` | The emulator step stops the API and the stand-in so it can finish |
| `dc946a1` | First version of these reports |
| `340cdc7` | Relaunch with `am start`, verified termination, crash capture; APK build id from the last non-docs commit |
| `722f717` | Reports updated (docs only). Its rebuild showed the APK was not reproducible |
| `0c07a03` | Reproducible APK, step 1: pin the build-machine IP resource; `verify-apk.sh` checks it |
| `4897d98` | Reports updated (docs only). Its rebuild showed the dependency-info block still differed |
| `4bc9f21` | Reproducible APK, step 2: no per-build dependency-info block; `verify-apk.sh` checks it. **Last non-docs commit**: the APK and emulator results above come from it |
| final commit | Report updates and the handover document (`docs/` only). See `docs/PHASE_7_1_FINAL_RELEASE_HANDOVER.md` |
