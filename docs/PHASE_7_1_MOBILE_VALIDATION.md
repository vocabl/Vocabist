# Phase 7.1 mobile validation

## Where the tests ran

All mobile tests ran in GitHub Actions on an Android 14 (API 34, google_apis, x86_64)
emulator. **Nothing was tested on a physical device.**

The workflow `android-emulator-smoke.yml` builds two x86_64 release APKs from the same
commit:

1. **Production configuration**, using the API `https://vocabist-api-staging.onrender.com`.
   It runs the existing launch smoke test: cold start, onboarding, sign-in screen, relaunch
   and a crash check. It never signs in.
2. **End-to-end configuration**: the same code, built with
   `EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE=1` and `EXPO_PUBLIC_BACKEND_URL=http://10.0.2.2:8000`.
   Cleartext HTTP is allowed in this build only. It talks to a throwaway stack on the runner:
   - PostgreSQL (pgvector) with migrations 001–024 applied
   - PostgREST behind `/rest/v1`, which is what supabase-py calls on Supabase
   - the real API with `DB_BACKEND=supabase`, so the production code path, SQL functions and
     RLS-protected tables are exercised
   - test accounts that exist only in that database. No real user credentials are used.

The UI is driven with adb (uiautomator dumps, taps, text input, deep links) by
`.github/scripts/ui_e2e.py`. It runs three times:

- **base:** NVIDIA and Azure not configured
- **nvidia:** the API restarted against a local NVIDIA stand-in
  (`.github/scripts/nvidia_stub.py`). This tests the "configured" paths only, not NVIDIA
  itself.
- **admin:** app data cleared, signed in as the test administrator

API-level checks (`backend/tests/e2e/api_e2e.py`) run against the same stack, both in this
workflow and in the backend workflow's `e2e-api` job.

## Results

| Test | Run | Result |
|---|---|---|
| Production-configuration launch smoke | every emulator run from `ac9634f` on | passed |
| UI end-to-end, base (no providers) | run 47865203385 (`6d90036`), completed successfully | **19 / 19 passed** |
| API end-to-end, NVIDIA stand-in | same run | **17 / 17 passed** |
| UI end-to-end, NVIDIA stand-in | same run | **2 / 2 passed** |
| UI end-to-end, admin | same run | **7 / 7 passed** |
| API end-to-end, base | backend `e2e-api` job, `9de9d77` and later | **82 / 82 passed** |
| API end-to-end, NVIDIA stand-in | backend `e2e-api` job | **17 / 17 passed** |

An earlier run on `cfeab7e` passed the same checks but did not finish on its own: the
emulator step waited for the API process the script had restarted. `6d90036` stops the API
and the stand-in at the end of the step, and the run on it finished in 6 minutes.

## The 24 requested items

| # | Item | How it was tested | Result |
|---|---|---|---|
| 1 | New-user onboarding | API: registration, not onboarded, onboarding completes, onboarded afterwards. UI: the welcome screen opens onboarding (prod-config smoke) | passed. The full onboarding form was not filled in through the UI |
| 2 | Returning-user login | UI: sign-in as the learner and as the admin. API: a second session from a new login | passed |
| 3 | Home and daily plan | UI: Home shows the plan. API: `/plan/today`, `/home/summary`, `/home/next`, `/mission` | passed |
| 4 | Vocabulary search | UI: Discover search finds "resilient". API: `/words?search=` | passed |
| 5 | Word details | UI: deep link to `/word/resilient`. API: `/words/{id}` and connections | passed |
| 6 | Saved words | UI: Saved tab. API: save and list | passed |
| 7 | Practice | API: start (idempotent), answers scored on the server, the same attempt not applied twice, completion, XP, streak. UI: Practice tab | passed. The UI did not answer questions; the API did |
| 8 | Smart Review | API: `/review/queue` (FSRS-6) and `/review/slipping` | passed. Not checked in the UI |
| 9 | Learning paths | UI: the paths screen opens. API: create and list | passed |
| 10 | Connected words | API: `/words/{id}/connections` | passed. Not checked in the UI |
| 11 | Reading | UI: the reading list. API: list, article and vocabulary | passed |
| 12 | Reading comprehension | API: `/articles/{id}/check` | passed. Not checked in the UI |
| 13 | Scenario practice | UI: the scenarios screen. API: import as REVIEW, hidden until reviewed, publish with review, questions checked | passed |
| 14 | Conversation replies | API: `/scenarios/{id}/respond` gives verified checks with `ai_unavailable_reason` when NVIDIA is off | passed. Not checked in the UI |
| 15 | Phrasal verbs and idioms | UI: the list shows the published "put off". API: import, review and publish gates | passed |
| 16 | Speaking listen-and-repeat without Azure | UI: picker shown, word chosen, "Listen" offered, "no score is shown", no Record button, no microphone permission prompt. API: status unavailable | passed |
| 17 | Learn From Anything | UI: visible on Practice without a disclosure | passed |
| 18 | Text and PDF import | UI: text pasted, words found. API: text and a generated PDF | passed. The PDF was not picked through the UI (no file picker in automation) |
| 19 | Photo capture without NVIDIA | UI: "not available right now" and the text/PDF link. API: 503 "not configured" with no provider call | passed. No photo was taken |
| 20 | AI Coach with NVIDIA configured | UI: "Explain it another way" is offered and shows an explanation. API: answer and cache | passed, **with the local stand-in, not real NVIDIA** |
| 21 | AI Coach without NVIDIA | UI: the "not available" note and no button. API: 503 | passed |
| 22 | Session resume after app restart | UI: still signed in after force-stop and relaunch. API: an unfinished session is visible from another sign-in and resumes with its answered item | passed. Resuming a session through the UI was not tested |
| 23 | Non-admin access to admin routes | UI: the admin deep link redirects to Profile. API: learner 403 and anonymous 401 on admin, import, publish and pre-review routes | passed |
| 24 | Admin navigation and provider readiness | UI: the dashboard, the Provider readiness screen (missing setting names shown, no values) and the NVIDIA pre-review screen | passed |

## Loading, empty, error and offline states

Tested:

- the error states of AI Coach and photo capture without NVIDIA
- the speaking picker's loading state, which renders before the words arrive
- the provider-unavailable states
- the API's honest 503 responses

Not tested on the emulator:

- network loss (offline mode)
- empty states for a brand-new account with no words

The existing frontend unit tests cover offline startup and recovery
(`tests/startup.test.mjs`, `tests/continuity.test.mjs`).

## Not validated

- A physical device.
- Real NVIDIA and real Azure.
- Purchases, Google sign-in and email delivery.
- The shipped arm64 APK's launch. It installs on the emulator, but React Native's SoLoader
  cannot load arm64-only libraries on an x86_64 image (see `docs/PHASE_7_1_APK_BUILD.md`).
  The launch tests above used x86_64 builds of the same code.

Evidence (screenshots, UI dumps, app logcat, result JSON) is in each run's
`emulator-smoke-evidence` artifact.
