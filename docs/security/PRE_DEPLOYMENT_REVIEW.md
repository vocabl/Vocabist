# PR #2 pre-deployment security review

Reviewed: PR #2 `security/remediation-2026-12` at `98e2d3d` (4 commits, 63 files, +4,834 / -288 against `main` = `b9d108c`).
Reviewer stance: strict. Nothing was merged, deployed, migrated in production, or changed in Render/Supabase.
No secret value appears in this document.

**Decision: CONDITIONAL GO.** The code is ready. Merging is **NO-GO** until the eight pre-flight conditions in section 9 are
confirmed by an operator, because three of them depend on production facts that cannot be seen from the repository
(the reset-link base URL, the proxy header layout, the existing admin pin). Details in sections 1 and 9.

## 1. PR review findings

### 1.1 Method
- Clean checkouts (git worktrees) of `origin/main` and of the PR head, independent of the earlier working copy.
- Re-ran everything the reports claim: hermetic backend suite, PostgreSQL suite, frontend typecheck/lint/tests, secret scan.
- Mutation testing: 13 one-line regressions of the fixes, to check that the tests would actually fail.
- Three end-to-end rigs built for this review, none used before: (a) a real `uvicorn` process; (b) a real **PostgREST 16.7** in
  front of the local PostgreSQL (the same HTTP layer Supabase uses); (c) the full stack uvicorn -> FastAPI (PR) -> PostgREST ->
  PostgreSQL, with migration 023 applied to the **running** system. Evidence: `docs/security/evidence/pre_deploy/`.

### 1.2 Claims verified against the code

| Claim in the reports | Verified how | Result |
|---|---|---|
| 890 backend tests pass, 143 skipped | clean worktree of the PR head | **890 passed, 143 skipped** |
| PostgreSQL suite 132 passed | clean worktree + local PostgreSQL 16 | **132 passed** |
| Frontend tsc / eslint / 168 tests; `secret_check` clean | clean worktree, `npm ci` | **all clean, 168/168** |
| 120/120 protected operations answer 401 | `route_auth_sweep.py` | **120/120** (also with a forged token) |
| Workflows and `render.yaml` still valid | YAML parse of all 7 workflows + blueprint | **valid** |
| Each of SEC-02..12, 16 is present in code | static assertions on the PR head | **15/15 present** |
| SEC-12 quoting works (previously "unit-tested only") | real PostgREST, hostile searches | **confirmed** (below) |
| New RPC returns what the Python wrapper expects | real PostgREST, 40 concurrent calls, limit 7 | **exactly 7 allowed** |
| Client roles can read nothing | real PostgREST with an `anon` and an `authenticated` JWT | **denied (42501) on `words`, `users`, `user_sessions`, `password_reset_tokens` and both new tables; RPC denied** |
| Forged `X-Forwarded-For` is ignored | real uvicorn, 6 logins each with a different forged left-most address, limit 3 | **401 401 401 429 429 429**, also if uvicorn is started with the old wildcard flags (the protection is in the application, not only the Dockerfile) |

SEC-12 on real PostgREST (`postgrest_real_check_result.txt`): on `main`, the search `x%,id.neq.0),(status.eq.DRAFT` returned
all 8 published words (the filter was rewritten) and `a,b` failed with "failed to parse logic tree"; with the PR, the first
returns 0 rows, `a,b` finds the one word literally named `a,b`, the DRAFT word is never returned.

### 1.3 Do the tests cover the vulnerabilities? Mutation results

| Regression introduced into the PR | Detected? |
|---|---|
| exams never locked (SEC-07) | yes |
| admin ignores verified email (SEC-04) | yes |
| Google never claims an unverified password account (SEC-04) | yes |
| docs always on (SEC-09) | yes |
| no `%PDF-` check (SEC-06) | yes |
| bcrypt inline again (SEC-05) | yes |
| visual-capture allowance removed (SEC-08) | yes |
| AI Coach allowance not refunded on failure (SEC-08) | yes |
| register rate limit removed (SEC-03) | yes |
| security headers removed (SEC-10) | yes |
| CORS middleware always on (SEC-11) | yes |
| PostgREST filter unquoted (SEC-12) | yes |
| first audio URL no longer validated (SEC-16) | **no, a real gap** |
| first-entry `X-Forwarded-For` (SEC-02, done in the remediation) | yes |

Gap fixed: `test_sec16_the_first_url_is_checked_before_any_request_is_made` (test only; it failed against the mutation, passes on the PR).
No application code was changed by this review.

### 1.4 Issues found by this review (not in the original audit)

| ID | Severity | Finding | Applied? |
|---|---|---|---|
| **R-1** | **High if its condition holds** (conditional release blocker) | **Emailed links are built from the request's Host header unless `PASSWORD_RESET_URL_BASE` or `PUBLIC_API_URL` is set** (`password_reset.public_base_url`, also used for the new verification link). Reproduced end to end: with both unset, a reset request sent with `Host: evil.example` produces `https://evil.example/reset-password#token=...` on `main` (a pre-existing password-reset poisoning path: the victim's click hands the token to the attacker's page) and, **new with this PR**, `http://evil.example/...` because the server now ignores `X-Forwarded-Proto` (`--no-proxy-headers`). With either variable set the link is correct and not controllable (`https://api.example.org/...`). The repository documents both variables as optional, and production values are unknown. | **No.** Condition: confirm the variable is set (section 3). Recommended follow-up patch: never build links from the request; if neither variable is set, send nothing and log. |
| **R-2** | Medium (conditional, operational) | **`TRUSTED_PROXY_HOPS=1` is an assumption.** Render appends the connecting address to `X-Forwarded-For` and does not clear what the caller sent (Render feedback forum, 2021); a Render staff reply in the same thread says "the first IP in the list is the real client IP", so the layout is not documented and Cloudflare sits in front. If the real client is not the right-most entry, every user resolves to one or a few proxy addresses and **per-IP limits become shared by everyone** (registration 10/hour, Google 30/15 min, reset 10/hour): sign-ups and Google logins would be refused for legitimate students. The new admin diagnostic detects this, but only after deploy. | **No.** Mitigation without code: deploy with generous temporary IP limits (section 3), verify, then remove them. Follow-up: use `CF-Connecting-IP` if the diagnostic shows Cloudflare headers. |
| **R-3** | Medium (product, school launch) | **Defaults are per address, and the audience is schools.** A classroom behind one NAT address shares `register_ip` (10/hour), `google_ip` (30 per 15 min, counts successful sign-ins too), `login_fail_ip` (50 failures per 15 min), `request_ip` (10 resets/hour). `register_global` (300/hour) can be exhausted by a botnet or a legitimate mass sign-up, blocking all new accounts. All are tunable with `RL_*` and need no code change. | **No.** Set values in section 3 before a school launch. |
| **R-4** | Medium (operational, conditional) | **Verification emails share the sender quota with password-reset emails.** Every registration now sends one email. Resend's free plan is limited to 100 emails a day (3,000 a month); a busy day would make password-reset emails fail silently (the API logs `send_failed`). Registration itself never fails. | **No.** Confirm the plan and expected daily sign-ups (section 3). Follow-up: a switch to send verification email only on request. |
| R-5 | Low | Installed app builds that still validate 6 characters get `422` with an array body from the server; the app shows "Request failed (422)". Affects only passwords of 6-7 characters on register, reset or change. | No. Release note; ship the frontend change with the backend. |
| R-6 | Low-Medium | After deployment **all existing password accounts are unverified**. One who later taps Google with the same address keeps progress but loses the password and is signed out elsewhere (the intended SEC-04 behaviour, irreversible by rollback). | No. Support note (runbook A8); a verify prompt is on the roadmap. |
| R-7 | Low | Cost of the shared store: login = 2 database round trips (more on failure), register 2, search 2, lookup/import/build 1, visual scan 2, each up to 3 s timeout. Region of Supabase vs Render is unknown. Search and lookup limits could be local-only. | No. Watch latency after deploy; follow-up to make high-frequency limits local-only. |
| R-8 | Low | `CORS_ORIGINS` default changed from `*` to none. If a browser client (the planned web admin) currently relies on the default, it will stop working until the origin is listed. The app is unaffected. | No. Check before deploy. |
| R-9 | Info | After applying a migration with plain PostgreSQL + PostgREST, the schema cache must reload before new functions are visible (observed locally; Supabase reloads it on DDL through an event trigger). If `PGRST202`/"not found in schema cache" ever appears: `NOTIFY pgrst, 'reload schema';`. The API degrades safely meanwhile. | Documented here. |
| R-10 | Info | `FORWARDED_ALLOW_IPS` and the Dockerfile flags no longer matter for security (the application ignores uvicorn's rewritten client), so a leftover value on Render cannot re-open SEC-02. | Reports said "must be unset"; "should be unset" is accurate. |

No defect was found in the SEC-01 to SEC-17 implementations themselves beyond the one test gap.

### 1.5 Corrections to the earlier reports
- `SECURITY_REMEDIATION_REPORT.md`, SEC-12: "not run against a real PostgREST" is superseded by section 1.2.
- `SECURITY_REGRESSION_TEST_REPORT.md`, "What was not tested": real PostgREST is now tested (section 1.2); email delivery, Google, NVIDIA and Render remain untested.
- `PRODUCTION_SECURITY_RUNBOOK.md` A4: "`FORWARDED_ALLOW_IPS` must be unset" -> "should be unset"; `PUBLIC_API_URL` / `PASSWORD_RESET_URL_BASE` are **required** (R-1); add the checks R-2 to R-4.

## 2. Migration 023 safety assessment

Reviewed line by line and exercised on PostgreSQL 16 (Supabase uses 15; nothing used is version-specific).

| Question | Finding |
|---|---|
| SQL correctness | Valid; `psql -1 -v ON_ERROR_STOP=1` applies it twice with no error. `INSERT ... AS c ... ON CONFLICT DO UPDATE` is valid. Argument validation raises `22023` for a bad key, limit, window or cost. |
| Schema compatibility | Requires `public.password_reset_tokens` (010) and implicitly `users`/`user_sessions` (003). Missing 010 -> raises "run 010 first" in the first statement; in one transaction nothing is left behind (tested: 0 tables, 0 columns). |
| Transaction safety | One script, single transaction under `psql -1`. The Supabase SQL editor runs the pasted script as one request. The `ALTER TABLE users ADD COLUMN ... NOT NULL DEFAULT FALSE` is metadata-only on PostgreSQL 11+ (no rewrite) but takes a brief `ACCESS EXCLUSIVE` lock on `users`: run in a quiet period; it waits behind long transactions rather than breaking them. |
| Existing data | Only one write: `UPDATE users SET email_verified=TRUE ... WHERE password_hash IS NULL` (Google-created accounts; sub-second at current size). No row is deleted or altered otherwise. Tested on a populated local database: rows preserved through apply, rollback and re-apply. |
| Indexes / constraints | `rate_limit_counters` PK `(key, window_start)` serves the only access pattern; `window_idx` serves the purge; key length 1-200 and `hits >= 0` checks; verification tokens: unique hash, FK to `users` with `ON DELETE CASCADE` (account deletion keeps working: tested), expiry and user indexes. |
| Permissions | RLS on, no policies, all grants revoked from `PUBLIC`/`anon`/`authenticated`, `service_role` only; functions `SECURITY INVOKER`, fixed `search_path`, EXECUTE revoked from clients. Confirmed on real PostgREST: anon and authenticated are refused on both tables and the RPC. The security baseline tests (every table has RLS, no client privilege on any function) pass with 023 applied. Note: like 019/022 it revokes sequence privileges for client roles schema-wide, which is the intended posture. |
| Atomic quota enforcement | `INSERT ... ON CONFLICT DO UPDATE ... RETURNING` serialises on the row. 40 simultaneous PostgreSQL connections against limit 7 -> exactly 7 allowed; the same through real PostgREST HTTP -> exactly 7. Denied attempts still increment (fixed window); quota callers refund, rate-limit callers do not need to. |
| Email verification dependencies | Tokens reference `users`. The app tolerates the table or column being absent: registration, login, reset, Google sign-in all still work and the missing store is logged. |
| Rollback | The header's rollback statements work: tested on a populated database (2 users inserted, tables/columns dropped, rows preserved). **Old code (`main`) passes the whole PostgreSQL suite (119 tests) with 023 applied, and again after rolling 023 back.** |
| Side effects not reversible by rollback | `email_verified` values and any password discarded by a Google claim. |

### Is applying the migration BEFORE the new code safe? **Yes.**
Old code simply ignores the new columns and tables (119 old-code PostgreSQL tests pass against a 023 database). This is
the recommended order.

### Is the opposite order (code first) safe? **Yes, degraded.**
Verified on the full live stack: with the new code running against a database still at 022, register, login, session use,
exam locking and admin checks all work; limits fall back to per-process counters (the log shows
`rate_limit_store_unavailable`), the verification email is not sent (`store_unavailable`). Applying 023 to the running system
then activates the shared limits and verification emails without a restart (6xx errors in the log: 0). Not recommended, but it is
not an outage.

## 3. Render environment checklist

Render rebuilds/restarts on every environment save, so **every** change below takes effect only after the service restarts
(a redeploy of the same code is enough). Values are never shown here. "R" = required for correct behaviour.

| Variable | R? | Expected format | Security implication | Recommendation |
|---|---|---|---|---|
| `DB_BACKEND` | **R** | `supabase` | If unset, the app falls back to the legacy MongoDB backend and fails at start | Must equal `supabase` (already in `render.yaml`) |
| `SUPABASE_URL` | **R** | `https://<ref>.supabase.co` | Public address of the project REST API | Unchanged. This and the key below are the app's **only** database connection: the API does not use the `postgres` password, so rotating it does not break the app |
| `SUPABASE_SERVICE_ROLE_KEY` | **R** | secret key string | Full database access (bypasses RLS) | Server only; rotate per section 4; never print |
| `NVIDIA_API_KEY` | **R** for AI | secret | Paid provider | Unchanged |
| `SUPABASE_DB_URL`, `DATABASE_URL` | no | URL with password | Contains the leaked-credential type | **Must be absent** (the API does not read them); delete if present |
| `PUBLIC_API_URL` | **R (R-1)** | `https://vocabist-api-staging.onrender.com` (no trailing `/api`) | Base of every emailed link and audio URL; unset = built from the request Host and `http` | **Set** (or set `PASSWORD_RESET_URL_BASE`); verify with a reset email |
| `PASSWORD_RESET_URL_BASE` | alt. to the above | same | same | Either one is enough |
| `ADMIN_EMAILS` | **R** for admin | comma-separated addresses | Allow-list of admin identities | Keep; no spare addresses |
| `ADMIN_USER_IDS` | **R** (SEC-04) | comma-separated `user_xxxxxxxxxxxx` | Pins administrators to exact accounts. If unset, admin needs a **verified email**: an existing password-registered admin is not verified at deploy and loses admin until verified | **Set first, before the deploy**, to the existing admin's id. It can be saved while the old code still runs (the old code already treated it as a second required list), so it is a safe pre-step |
| `TRUSTED_PROXY_HOPS` | no (default 1) | integer 0-5 | Number of proxies whose appended entry is trusted. Too low = forgeable; too high or wrong = everyone shares one address (R-2) | Leave `1` for the first deploy, **verify with the diagnostic**, change only if it shows a proxy address |
| `TRUSTED_PROXY_CIDRS` | no | comma-separated CIDRs | Only honour forwarded headers when the connecting peer is inside | Leave unset (Render peer addresses are not fixed) |
| `FORWARDED_ALLOW_IPS` | no | n/a | No longer used for security (R-10) | Unset; never `*` |
| `VOCABIST_ENV` | no | unset / `production` | `development` or `test` publishes `/docs` and `/openapi.json` | **Unset** in production |
| `VOCABIST_DEV_MOCK_PAYMENTS` | no | n/a | with `VOCABIST_ENV` development enables fake purchases | **Unset** |
| `CORS_ORIGINS` | no | `https://admin.example.org,https://...` | Unset = no cross-origin access. `*` = any website may call the API with a bearer token (no cookies are used) | Unset unless a browser client exists (R-8); never `*` |
| `EMAIL_PROVIDER` / `RESEND_API_KEY` / `EMAIL_FROM` | **R** for verification and resets | `resend` / secret / `Vocabist <no-reply@verified-domain>` | Unset = no email at all (resets also fail silently) | Configure; confirm the plan covers daily sign-ups (R-4) |
| `EMAIL_VERIFICATION_TTL_HOURS` | no | integer 1-168 (default 48) | Lifetime of a verification link | Default |
| `PASSWORD_RESET_TTL_MINUTES` | no | integer 5-120 (default 30) | Lifetime of a reset link | Default |
| `BCRYPT_CONCURRENCY` | no | integer 1-8 (default 2) | Parallel password checks. Higher = more CPU contention on 0.5 vCPU | Default `2` |
| `PDF_EXTRACT_TIMEOUT_S` | no | seconds (default 20) | Time before a PDF is abandoned | Default |
| `RL_*` | no | `RL_<NAME>[_FREE\|_PRO]=limit` or `limit/window_seconds` | Limits for rates and allowances; a bad value is ignored and logged | See below |
| `GOOGLE_OAUTH_CLIENT_IDS`, `REVENUECAT_*`, `LOG_LEVEL` | as today | | | Unchanged by the PR |

Suggested `RL_*` settings for the **first deploy** (until the diagnostic confirms the client address), then remove:

| Variable | Temporary | Normal default | Why |
|---|---|---|---|
| `RL_REGISTER_IP` | `500/3600` | `10/3600` | R-2/R-3 |
| `RL_GOOGLE_IP` | `2000/900` | `30/900` | R-2/R-3 |
| `RL_LOGIN_FAIL_IP` | `500/900` | `50/900` | R-2 |
| `RL_REQUEST_IP`, `RL_CONFIRM_IP`, `RL_VALIDATE_IP`, `RL_VERIFY_IP` | `500/3600` each | `10/3600`, `10/900`, `30/900`, `30/900` | R-2 |
| `RL_REGISTER_GLOBAL` | `2000/3600` | `300/3600` | R-3 (keep raised if a school launch is planned) |

Per-email limits (`login_fail_email`, `request_email`) stay at the defaults: they do not depend on the client address.
For a school launch keep `RL_REGISTER_IP` and `RL_GOOGLE_IP` permanently raised (for example 200/hour and 300 per 15 minutes).
Free allowances (`RL_Q_VISUAL_EXTRACT_FREE`=3/day, `RL_Q_AI_DEFINE_FREE`=20/day, `RL_Q_SEMANTIC_SEARCH_FREE`=150/hour) are
product choices: decide before launch; they change behaviour for free students.

## 4. Credential rotation procedure (to be performed by an operator; not performed)

Facts: the API reaches the database only through `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY`. The leaked secret is the
`postgres` **database password**, which the running application does not use.

**A. Preparation (read-only, 15 minutes)**
1. List everything that might hold the old password: your password manager, local `backend/.env` files, SQL clients, the Supabase CLI, any CI/automation, any old Emergent or Cloud Run environment, Render `SUPABASE_DB_URL`/`DATABASE_URL`.
2. Check Supabase Dashboard -> Database -> Backups: a restorable backup/PITR point exists (take a manual export of `users` if not).
3. Run production verification queries 1-8 of `docs/SUPABASE_SECURITY_VERIFICATION.md` and save the output (baseline).
4. Pick a quiet period. Prepare a long random new password in a password manager (do not paste it anywhere else).

**B. Rotate the database password** (Supabase Dashboard -> Project Settings -> Database -> Reset database password)
1. Reset it. Wait for completion.
2. Update the stores found in A1 (new value only from the password manager).
3. **Application connectivity check** (should be unaffected): `GET /readyz` -> `"database": true`; sign in with a test account; open Home.
4. **Old credential rejected** (type the OLD password at the prompt, never on the command line):
   `read -rs PGPASSWORD; export PGPASSWORD; psql "host=db.<ref>.supabase.co port=5432 user=postgres dbname=postgres sslmode=require" -c 'select 1'; unset PGPASSWORD` -> `password authentication failed`.
5. **New credential accepted** the same way with the new value.
6. Supabase -> Logs -> Postgres: look for `postgres` logins from unknown addresses (retention limited; absence is not proof).
Rollback: none and none wanted; a tool that breaks gets the new password. If the app breaks, the cause is something else (it does not use this password): check `SUPABASE_URL`/key unchanged.

**C. Clear user sessions** (decide using query 7 of the verification file)
- If `raw = 0` (all session tokens are stored hashed, migration 020 applied): clearing is a precaution; do it if there is any sign of unauthorized access, otherwise optional.
- If `raw > 0`: **must** clear, because raw tokens were readable.
- `DELETE FROM public.user_sessions;` in the SQL editor. Effect: every student signs in once more; no learning data changes. Verify: `SELECT count(*) FROM public.user_sessions;` is 0, then grows as students sign in.
- Do it **after** the deploy if you are deploying the same day (the new code's login is the first thing students meet), or before; either is safe.

**D. Service-role key: rotate or not?**
- Not found in Git. Whether the old database password could reveal it depends on project age: projects created before the new API-key system could expose the JWT secret to the `postgres` role (the incident document's assessment). Public exposure lasted about two months and cannot be excluded.
- **Recommendation: rotate**, because the cost is low if done in the right order, and the downside of a missed leak is total.
- Sequence: (1) if the project offers the newer secret keys, create a **second** secret key, set it as `SUPABASE_SERVICE_ROLE_KEY` on Render, verify (`/readyz`, a sign-in), then revoke the old key: no downtime. (2) If only the legacy JWT secret exists, rotating it invalidates the old keys immediately; have the new key ready and update Render at once: expect minutes of API errors. Do this in the quiet period, **after** step B.
- Verify: `/readyz` true; the OLD key is refused by the REST API (HTTP 401 with the old key against `SUPABASE_URL/rest/v1/words?limit=1`, using `-H "apikey: <old>"` typed from the password manager, never pasted into chat).
- Rollback: if the new value was mistyped, correct it in Render; the old key cannot be restored after a legacy rotation.

## 5. Remaining security risks and classification

| Finding | Classification | Reasoning |
|---|---|---|
| **SEC-03** email enumeration (register answers "already registered") | **Acceptable documented risk** | Rate limited (10/hour per client IP, 300/hour overall). The app's sign-up UX depends on the message; the data revealed (an address has an account) has low value for a vocabulary app; reset and login do not reveal it. Revisit with the verification UI (neutral sign-up flow). |
| **SEC-14** session rotation, device list | **Must fix soon** (not a release blocker) | Sessions are 7 days, stored hashed, revoked on reset/password change/Google claim. The gap (no "sign out everywhere", no device list) matters after a device theft; there is a mitigation (password change). Needs UI, so it is a feature. |
| **SEC-15** reset deep link (`vocabist://`) | **Must fix soon** (blocked on a domain) | Exploiting it needs a malicious app installed on the same phone that registered the same scheme and a user who requests a reset. Tokens are single use, expire in 30 minutes, and the owner is signed out of everything on completion. Needs App Links / Universal Links, which need a domain you control. Track it as a dependency, not a blocker. |
| **SEC-16** private-address DNS resolution (blind SSRF) | **Acceptable documented risk** | Reachable only through audio URLs stored from a third-party dictionary; IP literals, internal names, redirects to them and non-443 ports are blocked; the result is only "audio or not" (a boolean), no content is returned. Fix with an allow-list of recording hosts when convenient. |
| **SEC-17** learner imports published for everyone | **Product decision** | Existing, documented behaviour that the product relies on ("import then practise"). The PR reduces exposure (daily AI allowance, rate limits, field whitelist). Options for the product owner: publish imports as REVIEW, or make them private to the importer; decide before the user base grows. |
| **R-1** link base URL | **Release blocker until the variable is confirmed** | See 1.4. Cheap to confirm, severe if wrong. |
| **R-2** proxy layout | **Release blocker until a mitigation is chosen** | Mitigation exists (temporary limits + diagnostic), so it gates the *sequence*, not the code. |
| R-3, R-4 | Must fix soon (configure before school launch) | Configuration. |
| R-5..R-10 | Acceptable documented risk | See 1.4. |

Not covered by this PR and still open from the audit: no account-wide AI spend cap or kill switch, no real-user monitoring,
production RLS/network restrictions unverified, Pro purchase path unfinished, 20 published words.

## 6. Production verification checklist

Use dedicated test accounts only (create them, then delete them). Never use real learners. Expected results are exact.

| # | Area | Steps | Expected |
|---|---|---|---|
| V1 | Database connectivity | `GET /healthz`; `GET /readyz`; server log at startup | 200; `"database": true`; log line `rate_limit_store ... "shared": true` (if `"shared": false` with `APIError`, migration 023 is not applied or the schema cache needs `NOTIFY pgrst, 'reload schema';`) |
| V2 | Existing learner sessions | Before the deploy note the token of your own test learner session; after: `GET /api/auth/me` with it | 200, same `user_id`: sessions created before the release keep working |
| V3 | Existing progress | Before and after the deploy: `GET /api/progress` for the same learner; and `SELECT count(*) FROM public.user_word_progress;` | Identical totals; the release does not touch progress rows |
| V4 | Client IP spoofing | As admin: `curl -H "Authorization: Bearer <admin token>" -H "X-Forwarded-For: 9.9.9.9" https://<host>/api/admin/diagnostics/client-ip` from a network whose public address you know; repeat from a second network | `resolved` = your real address each time, **never** `9.9.9.9`; different for the two networks. If it is a Render/Cloudflare address or the same for both: change `TRUSTED_PROXY_HOPS`, redeploy, repeat. Only then remove the temporary `RL_*` values |
| V5 | Rate limits | 11 wrong-password logins for a made-up address `rl-test-<random>@example.org` (no account is created) | 10 x 401, then 429 with `Retry-After`; the forged `X-Forwarded-For` does not reset it. After removing temporary limits: 11 registrations from one network in an hour are refused (use throwaway addresses on a domain you own, then delete) |
| V6 | Admin authentication | Admin account: `GET /api/admin/me`; another verified, non-pinned account: same call; `GET /api/admin/dashboard` with the second | admin: `is_admin: true`; other: `false`, dashboard 403; unauthenticated 401 |
| V7 | Email verification | Register a new test account with a real inbox | Mail arrives within a minute with `https://<PUBLIC_API_URL host>/verify-email#token=...`; opening it shows "Your email is confirmed"; `SELECT email_verified FROM public.users WHERE email=...` = true; reopening the link answers 400 "invalid or has expired"; the log shows `email_verification_request ... "sent"` |
| V8 | Google sign-in | (a) a new Google account; (b) an existing Google-created account; (c) a **throwaway** password account with the same address, unverified | (a) signs in, `email_verified` true; (b) same `user_id`, progress intact; (c) same `user_id`, **password no longer works**, old sessions 401 |
| V9 | Password reset link | Request a reset for a test account, with `Host: evil.example` in the request | Email link starts with your `PUBLIC_API_URL` host, never the forged host (R-1) |
| V10 | AI quotas | Free test account: `POST /api/visual-capture/extract` four times with a 1x1 PNG data URL; search `GET /api/search/hybrid?q=...` | Calls 1-3: 200; call 4: 429 with `detail.code = "QUOTA_EXCEEDED"`, `upgrade: true`, `resets_at`; search keeps returning results (`semantic_limited` appears only after the hourly allowance); `SELECT * FROM public.rate_limit_counters` shows rows |
| V11 | Pro entitlements | Free account: `GET /api/exams/gre`; `GET /api/words?exam=gre`; then an admin-granted Pro test account (grant, test, revoke) | Free: `locked: true`, `words: []`, `total_words` > 0; `/words?exam=gre` 403 `PRO_REQUIRED`. Pro: full list. After revoking: locked again |
| V12 | PDF upload security | Upload (a) an HTML file named `x.pdf`; (b) a small real PDF; (c) a >8 MB file | (a) 415; (b) 200 with word groups; (c) 413 (or 413/400 from the platform's body limit); the API stays responsive during (b) |
| V13 | CORS | `curl -i -H "Origin: https://evil.example" https://<host>/api/auth/providers`; same with an OPTIONS preflight | No `access-control-allow-origin` header (unless `CORS_ORIGINS` lists that origin) |
| V14 | Security headers | `curl -i https://<host>/healthz` and `/api/auth/providers` | `x-content-type-options: nosniff`, `referrer-policy: no-referrer`, `x-frame-options: DENY`, `content-security-policy: default-src 'none'; frame-ancestors 'none'`, `strict-transport-security` (from the app, or the edge), `cache-control: no-store` on `/api/*` JSON |
| V15 | API documentation | `curl -o /dev/null -w "%{http_code}" https://<host>/docs` (also `/redoc`, `/openapi.json`); then `/api/admin/openapi.json` with a non-admin and with the admin token | 404, 404, 404; 403 for non-admin; 200 for admin |
| V16 | Authentication baseline | Run `docs/security/evidence/route_auth_sweep.py` locally on the deployed commit | 120 of 120 protected operations 401; public set unchanged |
| V17 | Monitoring, first 48 h | Render logs | no repeated `rate_limit_store_unavailable`; 429 share of `/auth/*` low (a spike means R-2/R-3); `email_verification_request` outcomes `sent` (not `send_failed`); no 5xx growth; login latency not degraded (R-7) |

## 7. Deployment sequence

```
P0  Pre-flight, read-only  (section 9: conditions C1-C8)
P1  Rotate the DB password (section 4B) and clear sessions if needed (4C)   [independent of the release, start now]
P2  Back up / confirm restore point
P3  Apply migration 023 in the Supabase SQL editor (quiet period); run the four verification queries of runbook A3
P4  Render env: save ONE batch containing ADMIN_USER_IDS, PUBLIC_API_URL (if missing), temporary RL_* IP limits,
    removal of FORWARDED_ALLOW_IPS / SUPABASE_DB_URL / VOCABIST_ENV if present
    (this restarts the OLD code with the new env: harmless, and ADMIN_USER_IDS is already honoured by it)
P5  Mark PR #2 ready, merge -> Render auto-deploys `main` (watch the deploy log and the startup lines)
P6  Verification V1-V16 in order; V4 (client IP) before anything else
P7  Remove the temporary RL_* values (keep school-launch values); redeploy; repeat V4/V5
P8  Service-role key decision (section 4D), preferably after P7
P9  48-hour monitoring (V17); then tick the runbook checklist and close SEC-01
```
The frontend change (8-character passwords) ships with the next app build; until installed builds are updated, 6-7
character passwords get the poor 422 message (R-5).

## 8. Rollback plan

| Situation | Action | Side effects |
|---|---|---|
| Sign-ups or Google logins blocked, 429s everywhere | Raise or remove the IP limits with `RL_*` (one env save); check V4; adjust `TRUSTED_PROXY_HOPS` | none |
| Reset/verification links wrong | Set `PUBLIC_API_URL` | none |
| Admin locked out | Add the admin's `user_id` to `ADMIN_USER_IDS` (or verify the email) | none |
| Emails failing | Check Resend quota/domain; sign-ups still work | verification mails missing |
| Latency from the shared store | Hot-fix not available by env alone; roll back or accept | |
| Any serious regression | Render -> the service -> **Rollback** to the previous successful deploy (or redeploy `b9d108c`) | Google-claimed accounts stay claimed; `email_verified` values stay; sessions stay valid (same hashed format); learning data untouched |
| Migration problem | Roll the API back first, then run the rollback statements from the migration header (tested on a populated database; old code passes its full suite afterwards) | loses only counters, verification tokens and verification flags |
| Wrong environment edits | Render keeps the environment history; restore | |

The database password rotation and key rotation are not rolled back (section 4).

## 9. Pre-flight conditions and final recommendation

| # | Condition (confirm read-only, do not assume) | Why |
|---|---|---|
| C1 | `PUBLIC_API_URL` or `PASSWORD_RESET_URL_BASE` is set on Render to the `https://` API address | R-1: reset-link poisoning and `http` links |
| C2 | The existing administrator's `user_id` is known and will be in `ADMIN_USER_IDS` (or the admin email is verified) | SEC-04: admin access |
| C3 | Migration 023 applied and its four verification queries pass | shared limits, verification |
| C4 | Temporary IP-limit overrides prepared; the diagnostic procedure (V4) agreed | R-2 |
| C5 | Resend plan covers daily sign-ups plus resets, or sign-up volume is known to be below 100/day | R-4 |
| C6 | `CORS_ORIGINS` current value reviewed; web admin usage known | R-8 |
| C7 | Restore point exists; quiet period chosen | rollback safety |
| C8 | Support note ready for the Google-claim behaviour and the 8-character rule | R-5, R-6 |

**Recommendation: CONDITIONAL GO.**
- The code: **GO.** All claimed fixes are present, 12 of 13 mutations were caught and the 13th is now covered, the full
  stack works with the migration applied before, after, and rolled back, and no regression was found in authentication,
  database connectivity or learning data.
- Merging now without C1-C8: **NO-GO.** Three production facts (C1, C2, C4) decide whether the first minutes after deploy
  are fine or whether students cannot sign up, an admin is locked out, or reset links are poisonable. They are cheap to
  check and cannot be checked from the repository.
- SEC-01 (database password) is independent: rotate regardless of the release; the incident is not closed until the old
  password is confirmed rejected.
