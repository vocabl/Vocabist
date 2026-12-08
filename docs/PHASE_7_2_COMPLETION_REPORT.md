# Phase 7.2 completion report

Full mobile app experience audit and UX polish. All work is on `main`. Nothing was deployed,
no migration was run, and no production data was touched.

## Starting point and an important limitation

- **Starting commit:** `ccdf10e`, with a clean tree.
- **The recording never arrived.** The screen recording named in the brief was not in the
  session or on disk. The audit is code-based, from the symptoms the brief describes.
  Nothing visual was changed on the strength of guesses about the video. Details are in
  `docs/PHASE_7_2_UX_AUDIT.md`.

## Acceptance criteria

| # | Criterion | Status |
|---|---|---|
| 1 | Preference saves work and persist correctly | **App side done; blocked by deployment.** The API saves and persists every preference, verified end to end, including after sign-out and sign-in and after an app restart. The app no longer shows unsaved values as saved, keeps the newest choice, and explains each failure with Try again. The production API most likely lacks `PATCH /preferences` (no deploy since `79706a4`), so saves can only work there after a deploy |
| 2 | Article word lookup has no indefinite loading state | done: bounded on server and app; errors are not "not found"; Try again; latest tap wins; tested on the emulator |
| 3 | Language and regional preferences are consistent | done: one explanation-language setting (server) used by Preferences, Profile and the word page; pronunciation is a separate device setting that is no longer overwritten on load; country never implies dialect (unchanged) |
| 4 | Unavailable reminders presented honestly | done: disabled and labelled; onboarding reminders step removed; never stored as on |
| 5 | Home remains focused on daily learning | unchanged: the daily plan is still first. No layout change without the recording |
| 6 | Word detail and practice remain reliable | done: sentence feedback has an AI caveat and accurate timeout messages; no XP or progress from sentences (backend test unchanged) |
| 7 | Mobile responsiveness and keyboard behaviour tested | **partly**: keyboard handling verified in code and on the emulator sign-in and import flows; other screen sizes, font scales and rotation **not tested** |
| 8 | Authentication, XP, FSRS, progress and sessions intact | done: 826 backend tests, 132 PostgreSQL tests, and the e2e checks for scoring, single XP, streak, review queue and cross-device resume all passed |
| 9 | Automated checks pass | done (see the table below) |
| 10 | Fresh ARM64 APK from the final commit | built from source `03dac05`; rebuild at the final docs commit in the delivery message |
| 11 | Pushed to `main` | done |
| 12 | No production deployment or migration | confirmed |

## Changes

**Backend** (`server.py`):

- `/lookup` returns only PUBLISHED library words. Drafts and REVIEW AI content never reach
  learners.
- The AI dictionary fallback is limited to 12 s and never asks for or returns a pronunciation.
- Every definition says where it came from: `vocabist`, `dictionary` or `ai`.
- A headword shared by several rows falls back to the dictionary instead of failing.

**App:**

- `PreferencesProvider`:
  - changes that fail roll back to the last server-confirmed value;
  - a request id per field means an older answer never overwrites a newer choice;
  - each failure reports its cause;
  - loading preferences no longer resets the pronunciation accent.
- The Preferences screen shows an inline, specific error with Try again. Region setup closes
  only once saved.
- Reminders are shown off and disabled with "Coming in a later update", and the onboarding
  reminders step is gone.
- Hints explain that "Explain meanings in" also drives word-page translation and that
  pronunciation audio is set separately.
- Profile replaces the device-only "Translation language" with the account's "Explain
  meanings in", linking to Preferences.
- The word page's "Show in your language" uses and updates that same preference. The old
  device value is only read as a fallback.
- Reading: the word sheet has clear loading, found, not-found and error states, with Try
  again, a 20 s limit, latest-tap-wins, per-visit caching and source notes.
- Sentence feedback: an AI caveat in the structured view and accurate timeout messages.
- New strings are in en, es, fr and de, keeping those dictionaries complete.

**Tests:**

- `backend/tests/test_phase72_api.py`: each preference alone, legacy and three-part zone
  names, reminders off, invalid zone refused, lookup published-only, source labels, no AI
  IPA, and the AI time limit.
- `frontend/tests/phase72.test.mjs`: rollback, ordering, error kinds, screen wiring,
  reminders, single language setting, and lookup states.
- e2e: 19 new API checks and 5 new UI checks.
- Two older frontend assertions were updated to the new intended behaviour, with stronger
  checks: onboarding has no reminders step, and the reminder switches are disabled.

## Test results

The results come from commit `03dac05`, the last commit that changed code.

| Check | Result |
|---|---|
| Backend tests | **826 passed** (run 47988489667) |
| PostgreSQL tests | 132 passed, 2 performance tests passed |
| Docker image smoke | passed |
| Real test-stack API (`e2e-api`) | 101/101 without providers; 17/17 with simulated NVIDIA; provenance tool verified |
| Frontend tests | **194 passed**, 0 failed, 0 skipped (run 47988489621) |
| TypeScript, ESLint, Expo dependency check | passed |
| Secret scan | passed |
| Dependency audit | passed on `88f1eed`; re-run on the final commit is in the delivery message |
| Android ARM64 APK build and verification | passed (run 47988489609) |
| Emulator (x86_64 builds) | **33/33 phone checks**, 101/101 and 17/17 API checks, 5/5 extra restarts (run 47988489520) |

The first push (`88f1eed`) failed two checks, fixed in `03dac05`:

- TypeScript: a `Switch` handler returned a Promise.
- e2e: the test sent manual time zone mode before the zone itself. That is a test-order
  mistake; the server correctly refused it.

## Remaining defects and limitations

- **Backend deployment blocker (P-1).** Production is behind `main`, including
  `/preferences`, migration 024 and Phase 7 and 7.1. Deploying it is a manual decision.
- **Hermes cold-start crash (open, from Phase 7.1).** It did not recur in this run (5/5 extra
  restarts, no crash report), but it is not fixed.
- **ARM64 launch not validated**, and no physical device was used.
- **Not tested:** screen sizes, font scaling, rotation, real offline mode and audio playback.
- **Home and other visual polish** need the recording, or a fresh one.
- **Words saved from the reader:** saving a word whose library entry is still in REVIEW
  attaches the saved-word record to that unpublished entry (`ensure_word`). Learners cannot
  open it until it is published. Not changed in this phase.

## Manual steps

1. Re-send the screen recording (or a fresh one) for the visual review.
2. When ready, deploy the API to Render with the documented migration order (see
   `PHASE_7_1_COMPLETION_REPORT.md`). Then check Preferences in the app: changes should save
   without the "server doesn't support" notice.
3. Install the APK on an ARM64 phone and run the cold-start test from the Phase 7.1 handover.
