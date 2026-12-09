# Phase 9 implementation report: performance, reliability and release readiness

Start: `7a42692`. Commits on `main`, all with `[skip render]`, nothing deployed, no production
database, migration or setting changed:

| Commit | Content |
|---|---|
| `d9d75b2` | Secret scan: narrow exclusion of the vendored Cloudflare packages, one reviewed false positive, self-test |
| `311bc1f` | Reliability and performance fixes (API and app) with tests |
| `f0bd804` | Test fix (a constant name a source test sliced on) and measurements in the pytest log |
| this commit | Audit, this report, the device checklist, the release checklist and the roadmap |

The audit is `PHASE_9_PERFORMANCE_RELIABILITY_AUDIT.md` (findings F-128 to F-148).

## Work completed

### Secret scan (F-92): fixed

- `scripts/secret_check.py` skips only `cloudflare-poc/python_modules/`,
  `cloudflare-poc/.dryrun/python_modules/` and `cloudflare-poc/.wheel-cache/` (anchored at the
  repository root). `.gitleaks.toml` has the same three paths in its allowlist.
- `cloudflare-poc/src`, `cloudflare-poc/results`, every other path, the full history and all
  rules stay scanned. A new self-test checks both: a synthetic connection string is ignored in
  the vendored paths and detected in `cloudflare-poc/src`, `cloudflare-poc/results`,
  `backend/python_modules/` and a nested look-alike path.
- The benchmark id in `cloudflare-poc/results/G.json:14` is listed in `.gitleaksignore` (tree
  and history fingerprints) as a reviewed false positive; the file's header now says only
  reviewed non-secrets may be listed from the current tree.
- **Result:** Secret scan run 48289839858 on `d9d75b2`: success, both jobs (tracked-file checker
  and gitleaks tree plus full history). Also green on `311bc1f` and `f0bd804`.
- Not done (owner choice): removing the 2,400 generated files of the proof of concept from the
  repository. It would shrink the repository; the history would still contain them.

### API

| Finding | Problem | Baseline | Change | Result |
|---|---|---|---|---|
| F-128 | Event reads truncated to an arbitrary subset above 1000 rows | one request, at most 1000 rows, no order | keyset pages of 1000 by `id` (BIGSERIAL), up to 50,000 rows, warning when capped (`db/supabase_repo.py`) | fake PostgREST client with `max-rows` 1000: 2,500 events read in 3 pages, each once, in order (3.2 ms with the fake client) |
| F-129 | bcrypt on the event loop | verify 223 ms; longest event-loop stall 228 ms (CI runner, cost 12) | `hash_password_async` / `verify_password_async` (`asyncio.to_thread`) in register, login, password change, account deletion, password reset | longest stall 6 ms with the check in a worker thread |
| F-130 | PDF parsing on the event loop, no time limit | whole parse blocks the loop | `asyncio.to_thread` with a 25 s limit (422 "took too long"; the app waits 60 s) | source test; the worker thread cannot be cancelled and finishes in the background |
| F-131 | `/words` loaded all progress for one page | one request per 1000 progress rows | `find_progress_by_words` for the page's ids (at most 100) | one request whatever the history size |
| F-141 | Unbounded dicts; duplicate-answer cache cleared wholesale | grew with users and URLs; at 5000 entries every entry and lock dropped | `process_state.py`: `bounded_put` (oldest evicted), `prune_unlocked` (held locks kept), `record_hits` (inactive users first) on every in-process dict | unit tests; ceilings 5,000 (attempts, completions, audio checks), 2,000 (speaking results), 10,000 users (hourly limits) |
| F-142 | Exception messages in logs | `%s`, e | exception type name only | source check |
| F-145 | Search text could change the PostgREST filter | `,` `(` `)` `"` `:` passed through | `postgrest_search_term` replaces reserved characters and wildcards with spaces (80 chars); `pgrst_quote` quotes values in `or=` and `in.()` filters | unit tests, including `a,status.eq.DRAFT` |

### App

| Finding | Problem | Change |
|---|---|---|
| F-136 | Session ended on the server went unnoticed until the next start | `api()` calls a handler on 401 when a token was sent (not for `/auth/*`); the auth layer runs its single-flight `refresh()`, which signs out only if `/auth/me` also returns 401/403 (`src/utils/requestPolicy.ts` `isSessionExpiry`) |
| F-137 | Cached data of the previous learner stayed after a resume-time sign-out | `refresh()` calls `forgetLocalData()` on 401/403 |
| F-138 | Late responses refilled the cache after sign-out | `qc.cancelQueries()` before `qc.clear()` at sign-out, account switch and sign-in |
| F-139 | 4xx answers were retried | `shouldRetryQuery`: one retry for offline, timeout, 5xx, 408 and 429; none for other 4xx |
| F-140 | Session finish slow when offline; could run twice | a ref guard (reset when a session loads); the plan and day-summary reads run together and are skipped when `/practice/complete` could not reach the server |

No change to the daily-goal rules, progress, XP or the answer handler's counting. The answer
and completion paths keep their idempotency (attempt id, request id, database unique indexes).

### Proposals, not applied

- **F-126 shared limit store.** Not needed with one instance. Before scaling out: an additive
  table `rate_limit_hits(key text, bucket timestamptz, count int, primary key (key, bucket))`
  and an RPC `public.hit_rate_limit(key, window_s, max)` that upserts and returns whether the
  hit is allowed, in one statement. Test strategy: the same concurrency tests as
  `test_pg_new_word_allowance.py` (threads and processes against a `*_test` database), then a
  fallback to the in-process limiter when the RPC fails. No new service is needed.
- **F-134 index.** `CREATE INDEX CONCURRENTLY analytics_user_event_idx ON public.analytics_events
  (user_id, event, id);` after `EXPLAIN (ANALYZE, BUFFERS)` of `get_events_since` on production
  data shows a sequential filter. Not created as a migration in this phase.
- **F-132.** Load progress once per request in `/progress/overview` and `/practice/start`.
- **F-143.** External uptime monitor on `/readyz`; keep `/healthz` for Render.

## Files changed

- Backend: `server.py`, `db/supabase_repo.py`, `passwords.py`, `password_reset.py`,
  `process_state.py` (new), `tests/test_phase9_reliability.py` (new).
- App: `src/api/client.ts`, `src/auth/AuthContext.tsx`, `app/_layout.tsx`, `app/session.tsx`,
  `src/utils/requestPolicy.ts` (new), `tests/reliability.test.mjs` (new),
  `tests/continuity.test.mjs` (one assertion follows `catch (e)`), `package.json` (test list).
- CI and scanning: `.github/workflows/backend-auth-tests.yml` (test list), `.gitleaks.toml`,
  `.gitleaksignore`, `scripts/secret_check.py`, `scripts/tests/test_secret_check.py`.
- Docs: this report, the audit, `docs/PHYSICAL_DEVICE_TEST_CHECKLIST.md`,
  `docs/product/RELEASE_READINESS_CHECKLIST.md`, `docs/product/PRODUCT_QUALITY_ROADMAP.md`.

## Tests (actual results)

| Check | Where | Result |
|---|---|---|
| Frontend tests (`npm test`) | local and CI "Frontend checks" run 48291162912 (`311bc1f`) | 318 / 318 pass (314 before; `reliability.test.mjs` 4 new) |
| TypeScript (`tsc --noEmit`), ESLint | CI run 48291162912 | pass |
| Expo SDK compatibility (`npx expo install --check`) | CI run 48291162912 | "Dependencies are up to date" |
| Backend pytest (main suite) | CI "Backend tests" run 48291964379 (`f0bd804`) | 962 passed (951 before; 11 new in `test_phase9_reliability.py`) |
| PostgreSQL integration (migrations 012-024, concurrency, RLS, session tokens) | same run | 132 passed, 2 deselected; performance step 2 passed |
| API end-to-end against a container | same run | base 101 passed, 0 failed; NVIDIA stub 17 passed, 0 failed; a further end-to-end step 24 passed, 0 failed |
| Secret-check self-tests | local and CI | 10 / 10 |
| Secret scan | CI runs 48289839858, and the runs on `311bc1f` and `f0bd804` | success |
| Dependency audit | CI | success |
| Android preview APK (arm64) | CI run 48291162887 (`311bc1f`, the last app change) | success: build, verify, install on the emulator |
| Android emulator smoke test (x86_64 release build, production and end-to-end configurations) | CI run 48291964467 (`f0bd804`), first attempt | success: smoke steps and crash check passed; UI end-to-end base 31/31, NVIDIA stub 2/2, admin 7/7; API end-to-end 101/101; no WebView or Hermes crash in the logs |

Earlier failing step: run 48291163030 on `311bc1f` failed one test
(`test_word_lesson.py::test_example_audio_only_voices_stored_examples`) because a new constant
`_AUDIO_URL_CHECKS_MAX` matched the text a source test slices on. Renamed in `f0bd804`; the
next run passed.

**Mocks versus real providers.** Azure, NVIDIA, Resend, RevenueCat and Google are not called
by any of these tests: Azure and NVIDIA are replaced (HTTP mock transport or the NVIDIA stub
server), the others are not configured. No real-provider test was run.

### Android artifact (`311bc1f`)

| | |
|---|---|
| Run | 48291162887, artifact `vocabist-preview-arm64` (id 16278646349, zip 32,158,815 bytes) |
| APK | `vocabist-preview-arm64.apk`, 52,522,236 bytes, arm64-v8a only, `com.vocabist.app` 1.0.0 (1) |
| SHA-256 | `5d685d79d7647d28f0cca1e0a7a32b31409d6e7a66755fa99a1b6f0b2c091c4d` |
| Signer SHA-256 | `fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c` (preview signing) |
| Installed | on the CI emulator ("Success"); **not launched** on any ARM64 device (F-90) |

## Failures and limitations

- Physical devices: none used. Android ARM64 and iPhone are pending (F-90; checklist).
- No load test against production, no production logs and no `EXPLAIN` on production data.
  The measurements above are from CI runners and fake clients.
- The PostgREST page size assumes `max-rows` ≥ 1000 (the Supabase default). A lower setting
  would truncate again.
- The PDF worker thread keeps running after the 25 s limit until the parse ends.
- The 401 handler does not retry the failed request after a successful re-check; the screen's
  own retry or the next refetch does.

## Outstanding work and owner actions

See the release checklist (`docs/product/RELEASE_READINESS_CHECKLIST.md`) and the audit's owner
decisions. The main items are the ARM64 and iPhone tests, legal details, the payment provider,
Azure credentials, the speaking-event retention period, the session-cleanup cron job and the
database password rotation.

## Addendum: profile photo, dark mode, administrator access

Commits: `ebb7da5` (admin recovery), `ca5ceb5` (appearance), `70f0b18` (photo API, proposed
migration), `1c1fe40` (photo in the app, lockfile), `7f82991` (test fix), and the docs commit.

### Administrator access (F-152 to F-155)

- **Production restoration: not done.** It needs the production database and the Render
  settings, which only the owner has. Procedure: `docs/ADMIN_ACCOUNT_RECOVERY.md`.
- `backend/tools/admin_account.py`:
  - `diagnose EMAIL` prints facts only: accounts matching ignoring case, user id, password
    present, hash format accepted, Google-only, admin-list membership (if the owner exports
    the values), active sessions, and what they mean. Never a hash, token or password.
  - `reset-link EMAIL --confirm EMAIL --base-url https://…` creates the normal single-use reset
    link (hash stored, 30 minutes, earlier links cancelled; using it signs out every session)
    and prints it once to the operator's terminal; records `account_recovery_link_issued`
    without credentials. Refuses a mismatched confirmation, an unknown account and a non-https
    address.
- `password_reset.create_reset_link` is shared by the email flow and the tool (no behaviour change
  for the email flow).
- Sign-in finds an account whose stored email differs only in case (exact match first; then a
  case-insensitive match with LIKE wildcards escaped, used only if exactly one account matches).
- No universal password, no new account, no role column, no endpoint that grants admin.
- Tests (`tests/test_admin_recovery.py`, in process): diagnosis without secrets; the reset link
  restores sign-in on the **same** account (user id, XP and tier kept), old sessions stop working,
  the link is single use; refusals; admin endpoints 200 for the listed account and 403 for an
  ordinary one and for a re-registered address when `ADMIN_USER_IDS` is set; the profile update
  body accepts no role; the allowlist is read only in `admin_routes.py`; LIKE escaping.

### Dark mode (F-151)

- `src/theme.ts`: `ColorTokens`, the unchanged light `colors`, a new `darkColors` (midnight navy
  `#0E1A2C` surfaces, warm ivory text, muted gold accents, pale blue-grey brand with navy text on
  it; no pure black, no violet, no green branding), `lightTheme` / `darkTheme`, a theme context,
  `useTheme()` reading it, and `makeStyles` rebuilding styles when the scheme changes.
- `app/_layout.tsx` `AppearanceRoot`: resolves the preference with `useColorScheme()` (System
  follows the phone live), provides the theme to every screen and toast, sets the status bar style
  and the native window background. `app.json` `userInterfaceStyle: "automatic"`.
- Settings → Appearance: System / Light / Dark chips; saved immediately on the device and in the
  account (`PATCH /preferences`, field existed already); kept for the device after sign-out. The
  Profile row shows the current choice. Messages in en, es, fr, de.
- Static colour imports removed from the root and auth layouts, tabs, `AppText`, `Skeleton`,
  `Toast`, the loading and connection screens; hard-coded colours replaced with tokens in
  `CefrBadge` (light shades unchanged), paywall, Visual Capture, the exam and import overlays and
  every admin screen (admin borders and tints now use translucent navy-mist, which reads on both
  backgrounds). The error boundary keeps light colours on purpose (it may draw outside the theme).
- The welcome screen keeps its ivory brand treatment and dark status-bar icons in every mode: the
  approved logo artwork is unchanged and stays on the background it was made for. The native
  splash stays ivory.
- Tests (`tests/appearance.test.mjs`): resolution rules; every dark token present; the light
  palette unchanged; 25 dark text/background pairs at WCAG AA 4.5:1 or better (lowest:
  onBrandSecondary on brandSecondary 4.7:1, then 6.0:1; body text 15.1:1); no pure black, no
  violet hues; context wiring; live system changes; status bar; persistence and sign-out; logo.
  Updated: `phase1.test.mjs` (appearance can now be saved; week start and difficulty still
  cannot), `structure.test.mjs` (subtitle follows the choice).
- Not verified on a device: the look of every screen in dark mode. CI typechecks and lints every
  file; the emulator journeys run in the light scheme. Screen-by-screen dark checks are in the
  device checklist.

### Profile photo (F-149, F-150)

- Storage decision: a database table, not Supabase Storage. The project has no Storage setup;
  Storage files are outside database backups; a table gets the same RLS baseline, migration
  tooling, account deletion (ON DELETE CASCADE) and CI tests as every other table.
- `backend/migrations/proposed/025_user_avatars.sql` (**not applied anywhere but CI**): one row per
  account, content type, bytes, size, pixel size, SHA-256; RLS on with no policies; no rights for
  PUBLIC, anon or authenticated; service_role SELECT/INSERT/UPDATE/DELETE; checks for type,
  300 KB, 64-1024 px and the hash. Kept outside the reviewed production sequence until approved.
- API (`server.py`, `avatar_images.py`): `GET /api/profile/avatar` (own photo as a data URL,
  `Cache-Control: private, no-store`), `PUT` (data URL; type read from the file header, not from
  the declared type; JPEG/PNG/WebP only; 300 KB; 64-1024 px; square within 1.25), `DELETE`
  (idempotent; also removes a Google picture). No route takes a user id. `users.picture` holds a
  version marker (`vocabist-avatar:<16 hex>`), never a URL. Without the table: 503 "Profile photos
  are not available yet" and the app shows initials. No Pillow: the API never decodes images.
- App (`app/settings/photo.tsx`, `src/utils/avatar.ts`, `useAvatarSource`, `Avatar`):
  - choose from photos or take a photo (expo-image-picker, already configured), the system square
    editor to crop and reposition (`allowsEditing`, `aspect: [1, 1]`), EXIF not read;
  - centre-square crop if needed, resize to 512 px and JPEG compression on the phone
    (expo-image-manipulator 57.0.23, added; 0.82, then 0.65, then 0.5 until it fits 300 KB);
    HEIC and PNG become JPEG;
  - preview, Save, Choose another, Cancel (also during "Preparing" and "Saving"; the request is
    aborted, and the stored state is re-read in case it already arrived), clear errors, Try
    again with the same photo after offline or server errors, permission denied with Open
    settings and Try again;
  - replace and remove; the same photo on Home, Profile and Account, fetched once per version and
    shared; a photo that fails to load shows initials.
  - Progress is shown as stages ("Preparing your photo…", "Saving…"): React Native's fetch gives no
    upload byte progress, and the upload is about 40-120 KB.
- Privacy: permission texts (iOS and Android), the Apple privacy manifest (Photos, linked, app
  functionality) and the privacy policy say profile photos are stored until removed; the speaking
  sentence was corrected (F-156).
- Tests: `tests/test_avatar_images.py` (header sniffing, declared type ignored, size, pixel and
  shape limits), `tests/test_avatars.py` (upload, replace, remove, owner-only, no id routes,
  rejected and failed uploads change nothing, 503 without the table, Google picture removable),
  `tests/test_pg_avatars.py` (PostgreSQL: RLS, no client-role rights, one row per account, limits
  enforced by the database, cascade on account deletion, idempotent), `tests/profile-photo.test.mjs`
  (rules and wiring).

### Owner actions added

1. Run `docs/ADMIN_ACCOUNT_RECOVERY.md` (diagnose, reset, set `ADMIN_EMAILS` and `ADMIN_USER_IDS`).
2. Approve and run `proposed/025_user_avatars.sql`; until then photos answer 503.
3. Check dark mode and the photo flow on an Android phone and an iPhone (checklist).

### Addendum test results (CI)

| Check | Run | Result |
|---|---|---|
| Frontend checks (tests, TypeScript, ESLint, Expo compatibility) | 48305264443 (`1c1fe40`) | 334 / 334 tests; typecheck and lint pass; "Dependencies are up to date" |
| Backend tests, main suite | 48305343415 (`7f82991`) | 975 passed |
| PostgreSQL integration (with `test_pg_avatars.py`) | same run | 136 passed, 2 deselected; performance 2 passed |
| API end-to-end | same run | base 101/101, NVIDIA stub 17/17, further step 24/24 |
| Android preview APK (arm64) | 48305264531 (`1c1fe40`, last app change) | success; APK 52,582,876 bytes, SHA-256 `e20f8dcd71bc6c7dbe009bfbe83cfb07d770c5ecc1642d4bd4f018021cabe6c6`, artifact 16286390827; installed on the emulator |
| Android emulator smoke and end-to-end | 48305343565 (`7f82991`), first attempt | success; UI base 31/31, NVIDIA stub 2/2, admin 7/7; no crash in the logs |
| Secret scan, dependency audit | every addendum commit | success |

Failed on the way: `70f0b18` (package.json without its lockfile, so `npm ci` failed in the app
workflows; fixed by `1c1fe40`) and one test in `test_avatars.py` that listed routes from the app
instead of the API router (fixed by `7f82991`).

The emulator journeys run in the light scheme; dark mode and the photo picker were not driven on
the emulator. Production: no migration applied, no setting changed, no account touched.
