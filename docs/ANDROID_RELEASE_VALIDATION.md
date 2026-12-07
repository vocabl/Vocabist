# Android release validation

**No physical device was used.** Evidence comes from CI builds and an Android emulator.

## Release candidate (security hardening release)

The release candidate is the `vocabist-preview-arm64` artifact of the **Android preview
APK (arm64)** run on the final `main` commit of this release; that run, its commit SHA,
build time and SHA-256 are listed in the final release report, because recording them in
this file would create a newer commit. Earlier builds of the same app code:

| Build | Run | Commit | Result |
|---|---|---|---|
| Preview APK, arm64-v8a, release build signed with the debug key (installable; not a Play Store signature) | `47748043364` | `fcf73c3` (last app change: new lockfile) | success, all `verify-apk.sh` checks |
| x86_64 release build + emulator smoke test (Android 14) | `47748043275` | `fcf73c3` | success |
| Earlier phase | `47696803173` | `906a7dc` | success (superseded) |

App changes in this release: dependency lockfile only (patched decode-uri-component and
minimatch, eslint 9.39.5). No screen or API-contract change. The new 429 sign-in message
is shown by the existing error toast.

`verify-apk.sh` checks every preview APK: package `com.vocabist.app`, version, the
arm64-only ABI, the signature, `https://vocabist-api-staging.onrender.com` (the live
production service) in the JS bundle, the build id, required routes and the launcher
activity. It also checks the bundled assets contain no tunnel or LAN hosts, NVIDIA keys
or service-role strings. Release builds ignore `EXPO_PUBLIC_BACKEND_URL` and any server
address saved on the device (`src/startup/startup.ts`, covered by `npm run test:startup`).

## Emulator smoke test (Android 14, API 34, x86_64; runs `47695330531`, `47748043275` and the final-commit run)

| Step | Result |
|---|---|
| Install and cold start | welcome screen ("Get started") after about 3 s |
| Get started | onboarding step 1 of 7 ("Where are you based?") rendered |
| Back, then "I already have an account" | sign-in screen with Email and Password fields |
| Force-stop and relaunch | welcome screen again |
| logcat | no FATAL EXCEPTION or ANR for `com.vocabist.app` |

Screenshots, UI dumps and the app's logcat lines are in the run's
`emulator-smoke-evidence` artifact (14 days). The test never signs in or registers, so
it writes nothing to the API.

## Code review of the app (static)

| Area | Finding |
|---|---|
| API address | one authoritative constant; release builds cannot be pointed elsewhere. The production service is *named* `vocabist-api-staging`. That is the live production API (`render.yaml`), but the name is misleading: rename it only when creating a new Render service |
| Secrets | the bundle check finds no keys; the app holds only the user's session token, kept in SecureStore |
| Session restore | the token is re-read at startup; only an explicit 401/403 from the session check signs the user out, network failures keep the session (`src/auth/AuthContext.tsx`) |
| Answer failures | a failed answer stays on screen for *Try again* with the same attempt id; 409 "finished elsewhere" shows the stored result; the server's session wins on conflict (`app/session.tsx`) |
| Rate-limited sign-in (new 429) | the sign-in screen shows the server's message ("Too many sign-in attempts. Try again in N minutes.") |
| Smart Review, listening, memory estimates | entry points in the Practice tab and the Progress screen; type-checked and linted in CI (`frontend-checks.yml`) |

## Automated app checks

`frontend-checks.yml` (TypeScript `tsc --noEmit`, ESLint, `npm test`: 149 tests) passed on
`1508fa0`, the last app change, and was re-run on `906a7dc`. Locally: `npm test` passed
149/149 (Node test runner). `tsc` cannot run locally (Expo base config not installed in
this environment).

## Manual checklist on a real Android phone (you)

Install the `vocabist-preview-arm64` APK from the latest `android-apk.yml` run (allow
installs from this source; uninstall an older build with a different signature first).

1. First launch: welcome screen, onboarding (country, language, English variant: choose
   International), finish.
2. Sign out, sign in with an existing account: onboarding is skipped, Home shows your
   plan and counts.
3. Practice -> Smart Review: answer 3 questions, then close the app from the app switcher.
   Reopen: "Continue learning" resumes at question 4.
4. Turn on flight mode, answer one question: an error with *Try again*; turn flight mode
   off, tap *Try again*: recorded once (XP rises by 10 or 2, not twice).
5. Finish the session: the summary appears; Home and Progress update; Progress shows
   "Memory (estimate)".
6. Listening practice (sound on), a reading article, saved words, and a sentence in "Use it".
7. Restart the phone, open the app: still signed in.
8. Optional: sign in on a second device and confirm the same unfinished session is offered.
9. Sign out, then enter a wrong password 11 times: the 11th attempt shows "Too many
   sign-in attempts. Try again in N minutes." (the correct password also waits).
10. Settings -> change password: this phone stays signed in; a second device signed in to
    the same account is signed out on its next request.
