# Performance & Reliability Report

## 1. Measured Android Startup & Emulator Telemetry (`main` Baseline `a11c580`)

From `android-emulator-smoke.yml` (`52913826935` `logcat-app.txt` & `logcat-e2e-app.txt`):
- **Cold unauthenticated startup (`ActivityTaskManager: Displayed com.vocabist.app/.MainActivity`):** `+3s693ms`
  - `[startup] +47ms app.init`, `+79ms splash.prevent`, `+176ms nav.ready`, `+219ms splash.hide`, `+257ms fonts.loaded`
  - `session.read`: `+706ms .. +865ms` (`159 ms` AsyncStorage read) -> `boot.no_session elapsedMs: 661 ms` -> `startup.complete {"path":"/welcome"}` at `+1031ms` after JS start.
  - **Defect spotted in logcat:** `[startup] +3741ms fonts.loaded {}` emitted a **second time** ~3.5s after initial mount.
- **Cold authenticated startup (`e2e-learner` against throwaway local E2E backend):**
  - Launch #1: `startup.complete {"path":"/home"}` at `+729ms` (`auth.me` `560ms`).
  - Across `9` sequential terminate/relaunch cycles (`boot.signed_in elapsedMs`): `595, 574, 576, 582, 567, 592, 625, 584, 295 ms` (`0` crashes, `0` failed restorations).
- **PR #44 post-fix Android emulator telemetry (`52919107011`, commit `6d5455c`):**
  - `fonts.loaded {}` now emits **exactly once** per launch (`+299ms` cold, `+64–89ms` warm).
  - Cold unauthenticated startup: `Displayed +2s893ms`, `startup.complete {"path":"/welcome"}` at `+644ms` (`+231ms` fonts / `+670ms` complete on second launch).
  - Authenticated launches: `Displayed +736ms–+835ms`, `boot.signed_in 563–588ms`, `startup.complete {"path":"/home"}` at `+687ms–+716ms` (`47/47` UI checks, `129/129` API checks, `5/5` restart cycles pass).
- **Physical-device profiling (`adb`): `NOT TESTED`** (no physical device connected in VM).

## 2. Measured Bundle & Asset Footprint (`npx expo export --platform android --clear`)

- **Android Hermes bundle (`entry-*.hbc`):** `6.2 MB` (`2,208` modules bundled in `38,285 ms`).
- **App asset directory (`frontend/assets`):** `1.4 MB` total on disk:
  - Custom typography (5 static `.ttf` weights: Outfit SemiBold/Bold `55 KB` each + DM Sans Regular/Medium/SemiBold `78 KB` each): `~367 KB` (`372K` on disk).
  - Brand images (`icon.png` `104K`, `adaptive-icon.png` `88K`, `splash-icon.png` `244K`, `vocabist-logo.png` `244K`, `vocabist-logo-master.png` `224K`, `favicon.png` `4K`).
- **Font assets from vector icon dependencies exported into `dist`:**
  - `MaterialDesignIcons.ttf`: `1.3 MB` (`@react-native-vector-icons/material-design-icons`)
  - `MaterialSymbols_400Regular.ttf`: `976 KB` (`@expo-google-fonts/material-symbols`)
  - Combined icon `.ttf` footprint: `2.28 MB` (`~27%` of uncompressed `.hbc` + assets). Not pruned automatically without custom icon-subsetting (flagged for future APK size tuning if needed; `52.48 MB` arm64 APK is well below Play Store's 200 MB limit).

## 3. Read-Only Live Render API Baseline (`https://vocabist-api-staging.onrender.com`)

| Endpoint | HTTP Status | Measured Response Time | Response Summary |
| --- | --- | --- | --- |
| `GET /healthz` | `200` | `0.3155s` | Liveness OK (no DB/AI calls) |
| `GET /readyz` | `200` | `0.5491s` | `database: true`, `nvidia_configured: true`, `ai_state: true` (`mode: database`) |
| `GET /api/auth/providers` | `200` | `0.2661s` | `{"email":true,"google":false}` |

*(Destructive load tests were deliberately NOT run against Render / production Supabase.)*

## 4. Safe Performance Optimizations Implemented & Verified

| Optimization | Problem Measured / Observed Before | Fix Implemented | Verified After Effect |
| --- | --- | --- | --- |
| **Eliminate duplicate queries in `GET /home/next` (`backend/server.py`)** | `home_next` called `get_or_create_profile(uid)` (1), called `practice_recommendations()` which called `list_learning_paths(uid)` (1), `get_or_create_profile(uid)` (2), and `_path_context(uid)` (1), and **then** called `list_learning_paths(uid)` (2) and `_path_context(uid)` (2) again — **5 duplicate queries/calls** on every Home load. | Extracted `_practice_recommendations_bundle()` returning `(payload, path_view)` so `home_next` reuses `prof` and `path_view` (keeping fallback isolation if recommendations error). | `test_home_next_efficiency.py` verifies `profile: 1, paths: 1, context: 1` per `/home/next` call (**2 -> 1** each) and preserves per-section error isolation (`2/2` pass). |
| **Lazy-gate `GET /exams` on Home (`frontend/app/(tabs)/home.tsx`)** | `home.tsx` mounted `9` concurrent queries (`summary`, `mission`, `plan`, `profile`, `topics`, `exams`, `next`, `spot`, `active`) even though `examsQ` is only read when `cont.source === 'exam'`. | Computed `cont` first and gated `examsQ` with `enabled: needExams` (`cont.source === 'exam'`) and conditional pull-to-refresh. | Reduces initial Home API burst from `9` calls to `8` (`-1` request on cold start/refresh for non-exam continuations) with `451/451` frontend tests & TypeScript clean. |
| **Throttle rapid tab-switch refetches on Home (`frontend/app/(tabs)/home.tsx`)** | `useFocusEffect` unconditionally re-fetched 5 endpoints (`active`, `summary`, `mission`, `plan`, `next`) on every tab switch regardless of elapsed time. | Guarded focus refetch with a `15s` cooldown OR immediate refetch when any query `isStale` (paired with `'home-next'` invalidation in `session.tsx`). | Zero redundant 5-call bursts when hopping rapidly between Home/Discover/Practice `<15s`; instant fresh updates immediately after session completion. |
| **Deduplicate `fonts.loaded` trace mark (`frontend/app/_layout.tsx`)** | `[startup] fonts.loaded` emitted twice (`+257ms`, `+3741ms`). | Guarded emission with `fontTraceSent = React.useRef(false)`. | Clean single trace mark per root mount. |

## 5. Performance Budget & Remaining Work

| Target | Budget | Current Status | Notes |
| --- | --- | --- | --- |
| Cold boot startup trace (`startup.complete`) | `<= 1.5s` (warm cache / JS) | `PASS` (`0.73s` signed-in, `1.03s` signed-out on x86_64 emulator) | Physical low/mid-tier arm64 cold timing still needs owner measurement on device. |
| Home initial API burst | `<= 8` requests | `PASS` (`9 -> 8` on non-exam sessions) | Future option: aggregate `/home/bootstrap` if Render latency matters on 3G. |
| Production JS bundle / APK size | `< 60 MB` arm64 APK | `PASS` (`52.48 MB` arm64 APK; `6.2 MB` `.hbc`) | `MaterialDesignIcons.ttf` + `MaterialSymbols` add `2.28 MB`; safe to keep or subset post-launch. |
| Render `/readyz` health | `< 1.0s` | `PASS` (`0.549s`) | Single always-on Starter instance (`0.5c-512mb`) — keep 1 instance per `render.yaml`. |
