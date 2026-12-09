# Phase 9 audit: performance, reliability and release readiness

The state of the app, the API and the release tooling at commit `7a42692` (the starting point
of Phase 9, verified as `main` and `origin/main`). It is based on reading the code, on CI runs
and on local tests. It is not based on a physical phone, production traffic, production
logs or the production database, none of which were available. What was changed is in
`PHASE_9_IMPLEMENTATION_REPORT.md`.

## Baseline

| Item | Value at `7a42692` |
|---|---|
| Working tree | clean, apart from three unrelated documentation files that were left untouched and not staged: `docs/SECURITY_INCIDENT_2026-12_DB_PASSWORD.md` (modified), `docs/PRODUCTION_MIGRATION_EXECUTION_PLAN.md`, `docs/PRODUCTION_MIGRATION_SAFETY_REVIEW.md` (untracked) |
| Frontend tests (`npm test`, Node) | 314 / 314 pass |
| Backend tests (CI "Backend tests", main pytest step) | 951 passed (run on `2bc033d`) |
| Android emulator smoke test | success on `7ddd065` (run 48284250484) |
| Android preview APK (arm64) | success on `7ddd065` (run 48284250458) |
| Frontend checks (TypeScript, ESLint, tests) | success |
| Dependency audit | success |
| Secret scan | **failure on every commit since `0f052e5`** (F-92) |
| CI workflows | Frontend checks, Backend tests, Android preview APK (arm64), Android emulator smoke test, Secret scan, Dependency audit, Brand assets, npm lock refresh, NVIDIA content pre-review, Production DB migrations (manual) |

### Runtime architecture (as found)

- API: FastAPI, **one uvicorn worker** (Dockerfile CMD), one Render instance on the Starter
  plan (0.5 CPU, 512 MB, `render.yaml`). Health check `/healthz` (process only). `/readyz`
  also checks the database but is not used by Render.
- Database: Supabase PostgreSQL reached through **PostgREST over HTTPS** (`supabase-py`
  `AsyncClient`), not a Postgres connection pool. Each repository call is one HTTPS request.
  Atomic operations (answers, plans, new-word allowance, session completion) are SQL RPCs
  (migrations 012-017).
- App: Expo SDK 57, Hermes, React Query (retry 1, stale 30 s, no persistence), token in
  SecureStore, `/auth/me` at start and after 5 minutes in the background.
- `cloudflare-poc/` is a proof of concept for Cloudflare Workers. It is not deployed by any
  workflow and is not part of the production runtime.

## Findings

Classes as in the roadmap (D defect, UX, P partial, O owner, E external, ? unverifiable).
Severity: C critical, H high, M medium, L low.

### Performance and data correctness

| ID | Finding | Class | Sev | Evidence | Reproduction |
|---|---|---|---|---|---|
| F-128 | `get_events_since` asked for `limit(5000)` with no ORDER BY. PostgREST returns at most `max-rows` rows per request (1000 on Supabase by default), and without an order the rows kept are arbitrary. Callers: learning day (daily goal day boundary), the new-word allowance, duplicate-attempt lookup at session level, progress charts, reading history | D | H | `db/supabase_repo.py:1139-1148` | a learner with more than 1000 `answer_submitted` events in a 30-day window (about 34 answers a day) gets a random subset in Progress; the fake-client test reproduces the truncation |
| F-129 | bcrypt (cost 12) ran on the event loop in register, login, password change, account deletion and password reset. With one worker, every other request waits while a password is checked | D | M | `server.py:286, 313, 2434, 2479, 2483`, `password_reset.py:313` | `tests/test_phase9_reliability.py::test_password_checks_do_not_stall_other_requests` measures the stall (numbers in the implementation report) |
| F-130 | PDF text extraction (up to 20 pages of an 8 MB file) ran on the event loop, with no time limit | D | M | `server.py:3996-3997` | a large or complex PDF on `/api/extract-pdf` stalls every request for the duration of the parse |
| F-131 | `GET /words` read **all** of the learner's progress rows (paged `select *`) to label the 30-100 words on one page | D | M | `server.py:503-505` | request count grows with the learner's history (one request per 1000 progress rows) |
| F-132 | `/progress/overview` reads the learner's full progress three times and `/practice/start` two or three times per request | P | M | `server.py:2277-2382` (`weak_word_ids`, `select_mission_words`), `server.py:1263, 1301` | Proposed: load once per request and pass it down. Not changed: these paths carry the daily-goal and new-word rules, and the change needs measurement on real data first |
| F-133 | Every authenticated request makes two sequential PostgREST calls (session by token hash, then the user row) with no cache | P | L | `server.py:122-137`, `session_tokens.py:49-68` | Proposed only: a short cache would delay sign-out and password-reset revocation; not worth it at current scale |
| F-134 | `analytics_events` has no `(user_id, event, created_at)` index; event reads use `(user_id, created_at)` and filter the event name afterwards | P | L | `migrations/007:145-150` | Proposed additive index (implementation report). Not created: needs `EXPLAIN` on production-sized data and owner approval |
| F-135 | `find_published_words` reloads the whole published `words` table every 60 s, without a lock, so concurrent requests at expiry each reload it | P | L | `db/supabase_repo.py:486-500` | Kept: the catalogue is small (523 entries audited in Phase 5) |

### Reliability and recovery

| ID | Finding | Class | Sev | Evidence |
|---|---|---|---|---|
| F-136 | A session that ended on the server while the app was open (7-day expiry, password reset elsewhere) was noticed only at the next start or after 5 minutes in the background; until then every screen showed errors | D | M | `src/api/client.ts` threw `ApiError(401)` and nothing reacted |
| F-137 | When `/auth/me` returned 401 during a resume check, the token was dropped but the previous learner's cached data stayed in memory | D | M | `AuthContext.tsx` `refresh()` set the user to null without `forgetLocalData()` |
| F-138 | Requests still in flight at sign-out or account switch could finish after the cache was cleared and refill it with the previous learner's data | D | M | `forgetLocalData()` and `finish()` called `qc.clear()` without `cancelQueries()` |
| F-139 | Every failed query was retried once, including 4xx answers that cannot change; with the 30 s request limit, a hung request kept a skeleton up for about a minute before the error appeared | UX | L | `app/_layout.tsx` `retry: 1` |
| F-140 | Finishing a practice session waited for the plan and the day summary one after the other, and also when the server could not be reached (each waiting for its own 30 s limit); a double tap on the last Next could finish twice | UX | L | `app/session.tsx` `finish()` |
| F-141 | In-process dicts without a ceiling: completed sessions, audio URL checks, speaking results and the hourly-limit dicts grew for the life of the process; the duplicate-answer cache was **cleared completely** at 5000 entries, together with the attempt locks | D | L | `server.py:1655-1658`, `:1832`, `:2797`, `:3446`, `:3597-3598`, `:4328`, `:4418` |
| F-142 | Exception messages were logged in home summary and progress overview (`%s`, e); a PostgREST error message can echo query values | D | L | `server.py:2268, 2303, 2313, 2328, 2347` |
| F-143 | The API process exits if the database cannot be reached at start (`seed_content` is not retried) and Render's health check (`/healthz`) does not check the database | P | M | `server.py:67-71, 4263, 4446-4464`, `render.yaml:25` | Owner decision: see "Health checks" below |
| F-144 | No central check of required environment variables. An unset `DB_BACKEND` falls back to MongoDB | P | M | `db/__init__.py:24`; `render.yaml` marks it required | Documented in the release checklist |

Checked and found correct:

- **Answers are idempotent.** The client sends the server-issued `attempt_id`; the server
  checks an in-process cache, then a lock, then the database unique index
  `analytics_answer_attempt_unique`. A retried answer never adds XP or progress twice
  (`tests/test_answer_atomic_api.py`, `test_pg_answers_and_plans.py`).
- **Session start and completion are idempotent** (`request_id`, the unique index
  `analytics_session_completed_unique`, migration 014).
- **A failed answer is retried with the same attempt id** and nothing is added to the
  results until the server confirms (`tests/continuity.test.mjs`).
- **Speaking never touches progress**, and a failed speaking check gives the hourly attempt
  back (Phase 7, mock-tested).
- **Daily-goal definitions** are unchanged in this phase (no change to `home_summary.py`,
  `daily_plan.py` or the answer handler's counting).
- **Request limits:** 12 MB body (9 MB form, `/extract-pdf` only), checked by the middleware
  and by Starlette's `max_body_size`; 60 s request limit (150 s for visual capture and admin);
  500 errors return a generic message and a request id.

### Process-local state and F-126 (speaking rate limit)

The API runs one worker per instance and Render runs one instance (`render.yaml` has no
scaling block). With that deployment every in-process limit is exact. With N instances or
workers, each limit becomes N times larger, and the duplicate-request caches stop covering
requests that land on another instance (the database indexes still prevent double counting
of answers and completions).

| Limit | Where | Effect of N instances |
|---|---|---|
| Speaking checks per hour (20 free, 100 Pro) | `_speak_hits` | up to N × the limit; Azure cost rises with it |
| Scenario replies, sentence feedback, translation per hour | `_reply_hits`, `_sentence_hits`, `_translate_hits` | up to N × the limit; NVIDIA cost |
| Login failures (10 per 15 min per email, 50 per IP) | `password_reset.LIMITS` | up to N × the limit |
| Speaking duplicate cache (10 min) | `_speak_results` | a retry on another instance is checked again (charged again) |

**Decision for F-126:** adequate for launch on one instance; no shared store added. A shared
store is needed **before** a second instance or worker is added. The proposal is in the
implementation report: one additive table with an atomic RPC in the existing Supabase
database, so no new paid service is needed.

### Secret scan (F-92)

Both scanners (`scripts/secret_check.py` over tracked files and gitleaks over the tree and the
full history) failed on 40 current-tree findings:

- 39 were in third-party packages vendored by the Cloudflare proof of concept
  (`cloudflare-poc/python_modules/`, `cloudflare-poc/.dryrun/python_modules/`): example
  connection strings in pydantic's documentation, a PEM header constant in cryptography,
  dnspython and passlib test vectors, a JWT example in PyJWT's package metadata. These are
  library sources produced by `pywrangler`, not Vocabist credentials.
- 1 was `cloudflare-poc/results/G.json:14`, flagged by gitleaks `generic-api-key`. It is a
  benchmark job id (`wait_until-…` plus a six-character suffix), not a credential.

The history step never ran, because the tree step failed first.

### Android crash F-110 (System WebView, SIGTRAP)

- **Evidence.** One occurrence: the first attempt of emulator run 48271849831 (`aa142f1`), in
  the production-build smoke step. The crash was in `libmonochrome` (Android System WebView)
  while React Native's cookie handler (`ReactCookieJarContainer` → `CookieManager`) loaded the
  WebView on the first network request of a cold start. The re-run of the same commit passed.
- **Recurrence.** Not seen again in the later emulator runs that completed: 48284250484
  (`7ddd065`) and 48291964467 (`f0bd804`), both on the first attempt.
- **Cause.** System WebView code on the x86_64 Google APIs emulator image, not Vocabist code.
  The app uses WebView only through React Native's cookie store and `react-native-webview`.
- **Crash detection is not weakened.** `emulator-smoke.sh` step 4 and `emulator-e2e.sh` still
  fail the run on any native or Java crash or ANR in the app process.
- **Decision.** No mitigation in code. Moving cookie initialisation would mean patching React
  Native networking for a crash seen once on an emulator. Keep it as a monitored finding, and
  check it on ARM64 phones (F-90), where WebView is updated through the Play Store.

### F-90: physical ARM64 device

The release APK is arm64-v8a only. The emulator image is x86_64, so CI installs the arm64 APK
but cannot launch it; the emulator smoke test runs a separate x86_64 build of the same code.
No physical-device evidence exists in the repository. A reproducible checklist is in
`docs/PHYSICAL_DEVICE_TEST_CHECKLIST.md`. **Status: pending (owner device).**

## Security observations

| ID | Finding | Sev | Impact | Evidence | Action |
|---|---|---|---|---|---|
| F-145 | Search text was put into a PostgREST `or=(...)` filter without escaping. A search with commas or brackets could add OR conditions to the `words` query or make it fail with a 500. The separate `status = PUBLISHED` condition still applied, so drafts stayed hidden | M | read-only filter manipulation within published words, and avoidable 500s; no cross-account data (the query has no user column) | `db/supabase_repo.py:422-426`; values in `get_word_by_canonical_or_headword` and `find_words_for_relations` were also unquoted | Fixed (implementation report) |
| F-146 | Speaking, AI and login limits are per process (see F-126) | L | abuse limits multiply if the API is scaled out | above | Before scaling: shared store |
| F-147 | `purge_expired_sessions()` is described as a pg_cron job, but no migration schedules it | L | expired session rows accumulate; they are rejected on use (`expires_at` checked on every request), so no access risk | `db/supabase_repo.py:7-8`, `session_tokens.py` | Owner: confirm the cron job exists in Supabase |
| F-148 | `CORS_ORIGINS` defaults to `*` | L | bearer tokens, no cookies, so no CSRF; acceptable for a mobile API | `server.py:44` | Keep, or set the admin web origin if one is added |
| F-127 | `speaking_attempt` events have no retention limit beyond account deletion | L | stores scores and word ids, no audio or text | Phase 7 | Owner decision (unchanged) |
| F-01 | Legal texts are drafts until the owner's details are set and reviewed | C | store submission and legal compliance | roadmap | Owner (unchanged) |
| — | Database password exposure in history (`docs/SECURITY_INCIDENT_2026-12_DB_PASSWORD.md`) | C | listed in `.gitleaksignore` as known; the incident document says the password must be rotated | `.gitleaksignore` | Owner: confirm rotation (this phase did not read or change the incident document's uncommitted edits) |

Checked and found correct:

- No secrets in the app bundle. `verify-apk.sh` fails the APK build if it finds an NVIDIA key,
  `service_role`, tunnel hosts or private addresses. The app talks only to the API.
- Session tokens: 256-bit random, stored on the phone in SecureStore, stored on the server
  only as SHA-256 hashes (`h1:` prefix), 7-day expiry checked on every request, all sessions
  removed on password reset (`docs/SESSION_TOKEN_SECURITY.md`, `test_pg_session_tokens.py`).
- Account isolation: every learner query filters by the authenticated `user_id` on the
  server; RLS and grants are checked in `test_pg_security_baseline.py`.
- Upload limits: PDF 8 MB and 20 pages, visual capture 10 MB, speaking 2.1 MB and 30 s.
- Logs: method, path, status, latency and request id; no headers, bodies, tokens or emails.
- Recordings: never stored on the server; on the phone only until the next recording or
  leaving the screen (Phase 7).

## Health checks (owner decision)

`/healthz` answers without touching the database, so Render keeps a running instance in
service during a database outage (requests then fail with 500/503 and the app shows its
error states). `/readyz` checks the database within 5 s. Using `/readyz` as Render's health
check would take the only instance out of service during a short database problem, which is
worse with one instance. **Recommendation:** keep `/healthz` for Render, and point an external
uptime monitor at `/readyz`. Changing `render.yaml` is a production setting and was not done.

## Owner decisions

1. ARM64 phone test (F-90) and iPhone test, using the checklist.
2. Retention period for `speaking_attempt` events (F-127).
3. Confirm the session-cleanup cron job (F-147) and the database password rotation.
4. An uptime monitor on `/readyz` (F-143).
5. Before adding a second API instance or worker: the shared limit store (F-126).
6. Approve, after `EXPLAIN` on production data, the `analytics_events (user_id, event, created_at)`
   index (F-134).
7. Unchanged from earlier phases: legal details (F-01), payment provider (F-10), Azure
   credentials (F-51).

## Addendum: profile photo, dark mode, administrator access

Audited before the addendum changes (commit `72c3dcf`).

| ID | Finding | Class | Sev | Evidence |
|---|---|---|---|---|
| F-149 | No way to add a profile photo; `users.picture` held only a Google picture URL | P | M | `server.py` `ProfileUpdateBody` (no picture), `Avatar.tsx` |
| F-150 | Supabase Storage is not used anywhere, has no bucket, policy, migration or test, and database backups do not include Storage files | I | – | grep of backend, migrations and docs; `docs/SUPABASE_BACKUP_AND_RECOVERY.md` |
| F-151 | Light appearance only: `useTheme()` returned a constant, `makeStyles` built styles once, eight files imported the static colours, about 70 hard-coded colours, `userInterfaceStyle: "light"` | P | M | `src/theme.ts`, `app.json` |
| F-152 | Original administrator cannot sign in ("Invalid email or password") | ? | H | owner report; see diagnosis below |
| F-153 | Sign-in looked emails up with an exact, case-sensitive match; rows migrated from MongoDB were not lower-cased | D | M | `db/supabase_repo.py` `get_user_by_email` (`.eq`) |
| F-154 | No operator tool to diagnose an account or issue a reset link when email delivery is not configured (the reset request then answers 200 and sends nothing) | P | M | `password_reset.py` `issue_reset`, `email_delivery.py` |
| F-155 | If the admin account is deleted while `ADMIN_EMAILS` lists its address and `ADMIN_USER_IDS` is empty, anyone could register that address (no email verification) and become administrator | P | H | `admin_routes.py` `is_admin_user` docstring |
| F-156 | The privacy policy said speaking recordings are deleted from the phone right after sending; since Phase 7 they stay until the next recording or leaving the screen | D | L | `app/legal/privacy.tsx` |

### Administrator diagnosis (F-152)

Without production access the account itself could not be inspected. The code shows:

- one sign-in path for everyone; admin access is `ADMIN_EMAILS` (+ `ADMIN_USER_IDS` when set),
  server-side only; no role column, no endpoint that changes it;
- the 401 message is the same for unknown email, wrong password, Google-only account and an
  unreadable hash (deliberately, to avoid revealing which emails exist);
- no code path in the programme changed any password or hash; the Phase 9 thread change keeps the
  same function and arguments; passlib-era `$2b$12$` hashes verify unchanged;
- likely causes: a different password, a Google-only account, an email stored in another letter
  case (fixed, F-153), or a deleted or other-environment account.

The exact owner procedure is `docs/ADMIN_ACCOUNT_RECOVERY.md`.
