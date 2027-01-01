# Vocabist — Master historical Android video QA (all three recordings)

Branch: `fix/historical-video-comprehensive-qa`
Starting `main`: `b5655e745fb87b0a1f9c072378cacd7513f40279` (PR #49 merged)
Final commit at report time: `78134fd2088b55a4b7a054d2040b23ad169911b7`
PR: https://github.com/vocabl/Vocabist/pull/51 (draft)

## A. Executive summary

Three recordings were investigated as one QA mission against current `main`. The PR #46 Raman work
(markdown rendering and mascot already in PR #45) was merged into this branch because it was still
open and `main` did not contain it. PR #50 (Games Hub) was reviewed separately and is not part of
this mission's scope; its CONDITIONAL GO review stands.

| Area | Status |
|---|---|
| Raman Markdown | ALREADY FIXED (PR #45); all assistant paths use `MarkdownMessage` |
| Spelling validation (develop/developer) | ALREADY CORRECT on `main`; regression-tested |
| Polysemous Smart Review (capital etc.) | **COMPLETE** (PR #46 merged here + blocker remediation) |
| Sentence feedback | **COMPLETE** (PR #46 merged + PR #48 paraphrase conflict resolved) |
| Pronunciation loading/cancellation | **COMPLETE** (PR #46 audio fixes, tests) |
| Phrasal Verbs & Expressions empty/error | **COMPLETE** (error no longer shown as empty; filters handled) |
| Learning Paths title | **COMPLETE** (AI can no longer rename a path away from the selected goal) |
| Exam metrics + subscription | VERIFIED (honest model + server-side locks, tests) |
| Hindi translation | **COMPLETE** (stale-request guards already present; cache added) |
| Listen & Repeat / Listening | VERIFIED (PR #48; "Compare" is playback, not scoring) |
| Real-World English | VERIFIED (PR #48 paraphrase support preserved through merge) |
| Easily Confused Words | VERIFIED (during/while content correct) |
| Learn From Anything / PDF | VERIFIED (size/page limits, scanned-PDF error, text retained) |
| Capture Words | VERIFIED (capability-gated; no fabricated OCR) |
| Read & Learn lookup | ALREADY FIXED (PR #45); tested |
| Listening drills | BLOCKED on editorial content (no published drills; honest empty state) |
| XP / FSRS-6 | VERIFIED unchanged (+10/+2, FSRS sole authority) |
| Visual regression | VERIFIED against approved design tokens; no redesign |

## B. Baseline

- `main` = b5655e745fb87b0a1f9c072378cacd7513f40279 (PRs #45, #48, #49 merged).
- PR #46 was open, so this branch merges it (Raman/polysemy/sentence/audio work from the Video 2
  follow-up) instead of duplicating it. Its independent review found blocked cases, which are fixed
  here. PR #50 (Games Hub) remains separate.
- PR #48's scenario paraphrase support was merged into `sentence_feedback` with PR #46's issue-typed
  feedback (signature `allow_paraphrase` preserved, 49 sentence tests pass).

## C. Raman and Smart Review

### C1. Markdown — ALREADY FIXED
`frontend/app/raman.tsx` renders every assistant message through
`MarkdownMessage` (`src/components/raman/MarkdownMessage.tsx`, `src/utils/markdown.ts`), including
`streaming={Boolean(m.streaming)}` for streamed and restored/persisted messages. No regex
stripping is used.

### C2. Spelling — ALREADY CORRECT on main
`practice_engine.score_answer` is exact normalized equality (case, accents, punctuation, whitespace).
Verified: develop = correct; developer, developing, develo = incorrect; " Develop ", "DEVELOP.",
"develop!" = correct. The spelling hint uses `headword[0] + "•" * (len-1)` with the correct length.
Session accuracy uses the server's one scoring path; the client `correct` flag is ignored.
Evidence: `tests/test_session_integrity_video2.py` (spelling matrix on both answer paths),
`tests/test_practice_engine.py::test_answer_evaluation`.

### C3. Contextual meanings — COMPLETE
PR #46 was merged, then the blocker-level failures found by its independent review were fixed in
`backend/data/word_senses.json` + `polysemy.py`:
- fine: "That's a fine idea" (was penalty); added quality sense;
- present: "Thank you for the present" (was "now"); gift collocations; added noun+adjective;
- bank: "The bank on the corner" (was "rely");
- record: "a new record" (was "best");
- subject: "subject to the weather" (was "subject to");
- object: "the objects to the police" (was "oppose");
- issue: "this issue of unemployment" (was magazine "edition");
- run: "ran to school" / "ran into the office" (were manage/candidate); added "extend" sense;
- capital: "capital of the firm" (was city; also fixed `re.I` `[A-Z]` bug);
- light: "very light" / "light lunch" (were weight/brightness); added "amount" sense;
- spring: "from spring to summer" (was jump);
- address: "address was broadcast" (was location); added "speak"/"write" senses;
- current: "the current flows" / "strong current" (were electric/flow);
- plus fair "pleasant", scale "music", mean "stingy", right "adverb".
- Disambiguation no longer decides a meaning from a single cue word.

Regression tests: `backend/tests/test_polysemy_review_regressions.py` (46 independently authored
sentences, no confidently wrong sense), `test_polysemy_audit.py` (20 words × senses × 2 modes),
benchmark 101/101 with held-out splits (dev 0.816 / test 0.814 / test2 0.822, zero confidently
wrong). Clear business "capital" contexts are used, e.g. "The firm needs more capital to grow.".

### C4. Sentence feedback — COMPLETE
- `sentence_feedback.py`: issue types grammar_error / word_usage / unnatural / style / acceptable,
  "why", one or two alternatives, AI-opinion overrule for informal English and accepted variants
  (the data is/are), target-word check shared with the word page and Raman.
- "I want to achieve big." → recommended change, "I want to achieve big things." (kept).
- "She has went there." → grammar correction "has gone". "I ain't going there." → accepted, informal.
- PR #48's `allow_paraphrase` scenario support is preserved (merged signatures, 49 tests).

### C5. Pronunciation loading — COMPLETE (PR #46 merged)
- `utils/playback.ts`: shared guard + fallback runner for word and example-sentence audio; stale
  requests never start after navigation; 40s deadline so loading always ends; player errors fall
  through. PR #45 timeouts and caches preserved.
- Tests: `tests/playback.test.mjs`, `tests/learning-quality.test.mjs`. `CONTENT_AUDIO_TTS` unchanged
  (off).

## D. Learning features

### Phrasal Verbs & Expressions — COMPLETE (empty/error distinction)
Root cause: `app/expressions/index.tsx` rendered every failed query as "Nothing here yet", so a
network/server error was shown as an empty catalogue. Fix: `q.isError` now renders
`InlineNotice` "Couldn't load expressions…" with Retry; filtered-empty and genuinely-empty states
are worded separately; no content is fabricated. Publication still requires an editor to approve
expressions (content is not auto-published).

### Learning Paths — COMPLETE
Root cause: AI copy could replace the goal title ("Advanced Academic English" for "English for
studying abroad"). Fix: `learning_paths.validate_ai_texts(..., goal)` rejects an AI title that does
not keep the goal's meaning (all goal content words: english/study/abroad etc.); `apply_ai_texts`
falls back to the deterministic goal title while keeping AI description/why. Stage titles,
levels, stage progress, resume/pause/switch stay unchanged. Regression: `test_ai_title_cannot_
move_the_path_away_from_the_selected_goal` (also verified the deterministic title).

### Listening exercises — VERIFIED
`practice_engine` listening questions build from stored sentences, only one option can be heard,
rebuild identically for server scoring, exact-answer scoring. 17 audio/listening/speaking tests
pass; loading/error/empty states are covered by PR #45/#48 remediation.

### Real-World English — VERIFIED (merge-preserved)
`scenarios.response_checks` uses the shared word/form check and sentence feedback, and PR #48
`allow_paraphrase` allows a natural reply without the exact target when the AI confirms it. Merge
into PR #46's issue-typed feedback preserved both behaviours (49 tests).

### Easily Confused Words — VERIFIED
`during` vs `while` entry: "During" introduces a noun (during the film), "while" a clause
(while I was watching), with correct answer keys and explanations; the shared comparison/exercise
validation is used.

### Listen & Repeat — VERIFIED
PR #48 covers permission, start/stop, playback, re-record, delete, interruption and cleanup.
"Compare with the model" plays the model audio; it is not automatic scoring. Automatic scoring is
only shown when a provider is configured (`assessable`), and the recording stays on the phone
otherwise ("Automatic pronunciation scoring is not available yet"). TTS stays off.

### Listening drills — BLOCKED on editorial content
`/api/drills` returns only published v2 drills and `available` reflects `CONTENT_V2_SQL`. The repo
has no published drills, so the learner-facing state is "No drills published yet" rather than
fabricated content. Action: content owner generates, reviews and publishes drills via the admin
content workflow; no code defect.

### Word Detail + Hindi translation — COMPLETE (cache added)
PR #48 added AbortController, sequence guards, cancel, partial-result and retry handling. Added:
module-level `translationCache` + in-flight dedupe keyed by `language|text`, so repeated taps and
returning to a word don't re-request; failures/aborts are not cached; stale responses cannot
overwrite the selected word; loading always ends (`finally`). `tests/master-qa.test.mjs` covers.

## E. Exam preparation

`exam_intelligence.compute_exam_readiness` builds the denominator from published exam words only;
coverage/mastery are separate percentages, observed accuracy needs >= 5 in-window attempts, and
unverified profiles carry `verification_status: unverified` / provenance. `test_exam_detail_and_
goal_enforce_locked_exams_server_side` verifies Free users are refused locked exams via direct
API calls (402/403), not just hidden UI. Tests pass (65 in the exam/scenario group).

## F. Learn From Anything + Capture Words

- Text/PDF extraction: 8 MB / 20 pages limits, parse timeout 25s, no-text 422, text retained on
  failure, empty/invalid input 400/413, duplicate classification uses canonical + saved/progress.
- Capture Words: `useCapabilities` gates camera/OCR; 503 "AI is not configured" instead of fake
  OCR; permission denied, no image, capture failure, OCR-unavailable and no-words are distinct
  states; images aren't stored. Tests: `test_visual_capture_offline.py`, `test_personal_vocab*`.

## G. Read & Learn

PR #45 lookup is intact: `lookup_candidates` (irregulars, -ing/-ed, plurals) → first published word;
external dictionary fallback; response distinguishes `found:false, lookup_status: not_found` from
`unavailable` (network error), and the sheet shows retry rather than "No definition found" for
failures. Covered by `tests/test_reading_api.py`, `test_phase6_reading.py`, frontend `reading.test.mjs`
(207 tests in the frontend suite include these). Search/filters/empty states unchanged.

## H. XP and FSRS-6

- Unchanged: `xp_gain = 10 if correct else 2` in all three answer paths; `_answer_props` records the
  server's verdict; idempotency by attempt id (in-process, persisted events, DB unique index);
  completions idempotent; client `correct` flag ignored.
- FSRS-6 remains the only scheduling/mastery authority; no diff in `fsrs_scheduler.py`,
  `smart_review.py`, `db/`, `migrations/`, entitlements, auth/session code. Tests:
  `test_practice_flow.py`, `test_session_integrity_video2.py`, `test_fsrs.py` (CI required).

## I. Visual QA

Approved tokens used (Warm Chalk/Ivory, Deep Lagoon, Coral-Tangerine, Honey Gold, dark teal-navy,
Outfit/DM Sans). Changes are behavioural (error/empty states, cache) plus PR #46's labelled
feedback; no redesign, no oversized mascots, no new animations. Screenshots from the Video 2
development sessions remain in `verification/video2/`; the merged code was exercised through
tests rather than new device captures.

## J. Test results

| Check | Result |
|---|---|
| Backend CI list + mission suites | **2224 passed, 39 skipped** (17 pre-existing PostgreSQL-only skips; 22 adversarial cases allowed to be uncertain/skipped because no high-confidence answer is safe) |
| Frontend `npm test` | **503/503** |
| TypeScript `tsc --noEmit` | clean |
| ESLint | clean |
| Raman validation benchmark | 101/101 (zero confidently-wrong senses on 46 adversarial cases) |
| `expo export --platform android` | OK (6.3 MB Hermes bundle) |
| GitHub CI | Backend tests, Frontend checks, Dependency audit, Secret scan: success. Android preview APK: build + emulator install success. |

## K. Unresolved items

1. **Listening drills** — no published drills. Action: content owner generates → reviews →
   publishes drills via the admin content pipeline. Code/API ready; no fabrication.
2. **Expressions / exam content** — availability depends on the production editorial state. Empty
   and error states are now honest. Action: editorial publication as required.
3. **Physical device** — no Android phone/emulator locally; the `android-apk.yml` workflow
   (APK build + emulator install) is dispatched; a physical-device pass is still required before
   release.
4. **Production data state** — the production DB was not read or modified, so published-content
   blockers are documented from code, not confirmed live.
5. PR #50 (Games Hub) remains open with its own CONDITIONAL GO review (separate from this PR).

## L. Git and PR

- Branch `fix/historical-video-comprehensive-qa` from b5655e7 (current `main`).
- Commits: `cbc58b2` (paths/expressions/translation), `3968f19` (merge PR #46 + polysemy blocker fixes), `78134fd` (report).
- PR #51 (draft): https://github.com/vocabl/Vocabist/pull/51
- No merges, no deploys, no production migrations, no production data changes, no secret changes.
- `CONTENT_AUDIO_TTS` unchanged (off); NVIDIA Lightning/Bolt untouched; Supabase/auth/FSRS/XP
  rules untouched.

## M. Final decision

**CONDITIONAL GO.** All reproducible Video 2/3 defects in scope are fixed or verified; the
remaining items are editorial content publication and physical-device verification, both
explicitly identified. No critical educational, security or data-integrity defect remains.
