# Vocabist security remediation report

Date: 2026-12-07 (remediation of the audit of the same date, `audit-reports/VOCABIST_AUDIT_2026-12-07.md`).
Branch: `security/remediation-2026-12` (from audited HEAD `b9d108c`). Not merged. Nothing was deployed and
no production system, credential or data was touched.

Commits (all pushed to `origin/security/remediation-2026-12`, each marked `[skip render]`):

| Batch | Commit | Scope |
|---|---|---|
| 1 | `fe633b5` | SEC-01 source checks, SEC-02, SEC-03, SEC-04, SEC-05, SEC-14, SEC-12 |
| 2 | `bbe22e3` | SEC-08, SEC-06, SEC-07 |
| 3 | `09799da` | SEC-13, SEC-09, SEC-10, SEC-11, SEC-16 (+ tests for SEC-12) |
| 4 | see `git log -1` on the branch | documentation, evidence scripts, admin diagnostic endpoint, final verification |

**Merging this branch to `main` deploys it: Render builds `main` on every commit
(`render.yaml: autoDeployTrigger: commit`). Apply migration 023 and follow the order in
`PRODUCTION_SECURITY_RUNBOOK.md` first.**

## 0. Preconditions checked

| Check | Result |
|---|---|
| Repository at audited HEAD | `main` = `b9d108c`, clean working tree, `origin/main` identical. A new branch was created because the system rules forbid committing to the default branch. |
| Audit line references | All spot-checked references matched `b9d108c` (register 272, login 295/309, Google 355, exam detail 640/669, gate 1264, visual capture 3649/3770, search 3615, lookup 3463, import 3499, build 3568, AI define 3412, AI coach 2857/2869/2907, `FastAPI(` 72, CORS 40/4130, `audio_url_ok` 2778, `/words` 487, limiter dicts 3860/3951, Dockerfile line 32). Two cosmetic ranges were off by one or two lines (`client_ip` is 167-169, the reset-page CSP header is at 362-376 in the audit's final text); no finding changed. |
| Findings reproducible | All 17 reproduced from code. SEC-02 and SEC-05 were also reproduced by running the audit's own PoC / benchmark (see section 3). **No finding was "not reproduced".** |
| Local PostgreSQL | A throwaway PostgreSQL 16 + pgvector was started locally (not a Supabase project). Migrations 001-023 applied twice each; the whole PostgreSQL suite (previously skipped: 130 tests) now runs: 132 passed. One local-only workaround: the bundled server has no `pg_trgm`, so those two index statements are stripped for local runs only. |

## 1. Summary

| | Before | After |
|---|---|---|
| Client IP behind the proxy | first `X-Forwarded-For` entry (forgeable) | entry written by our own proxy (right-most `TRUSTED_PROXY_HOPS`), uvicorn proxy headers off |
| Auth limits | per process, memory only, none on register/Google | shared PostgreSQL counters + in-process layer that survives store failure; register and Google limited |
| AI cost controls | none on 6 paid paths, a race on AI Coach | atomic per-student allowances, rate limits, input caps, refunds, config via env |
| Email ownership | never verified | verification link, admin needs verified email or pinned id, Google claims unverified password accounts |
| bcrypt | on the event loop (798 ms stall for 4 logins in the audit) | worker threads, 6 ms worst stall in the benchmark |
| Pro exam lists | returned to free users | withheld on every path |
| Public schema | `/docs`, `/openapi.json` with 42 admin routes | off unless `VOCABIST_ENV` is development/test |
| Authentication sweep | 117 of 117 protected operations answered 401 | 120 of 120 (117 baseline + 3 new protected operations) |

Open items that need an operator are in `PRODUCTION_SECURITY_RUNBOOK.md`. The most important: **rotate the
database password (SEC-01)**, apply migration 023 before the release, set `ADMIN_USER_IDS`, confirm
`TRUSTED_PROXY_HOPS`.

## 2. Findings

Status vocabulary: FIXED AND TESTED (fixed, covered by tests, no operator step beyond normal deployment) /
CODE FIXED / PRODUCTION PENDING (needs an operator step to take effect or to be verified) / PARTIALLY FIXED /
UNRESOLVED. "Production verified" is **No** for every finding: nothing was verified against production.

### SEC-01 · Critical · Database password in public Git history
- **Root cause:** a `postgres` role connection string and a password literal were committed in `backend/migrations/README.md` (commit `a4aa354`, still reachable from four branches). Rotation was never confirmed.
- **Verified:** history holds 2 URL-with-password matches and 1 literal in `a4aa354`; the current tree has only placeholders (`backend/migrations/README.md:95`, `<DB_USER>:{encoded}@<DB_HOST>`). No driver for direct Postgres is imported by any runtime module; the API reaches the database over HTTPS with the service-role key (so the leaked password is not used by the running app, but gives full database access to anyone holding it). The repository is public; GitHub secret scanning, push protection and non-provider patterns are all **disabled** (checked through the API; I did not change the setting).
- **Fix in code:** nothing left to remove from source. Added `test_security_repo_hygiene.py` (no credential-bearing DB URL, no literal DB password, no tracked `.env`, no service-role/NVIDIA key text in the frontend) so a regression fails CI. The rest of this finding is an operator task: rotate, revoke sessions, optionally clean history (runbook A1-A3, A7). **Deleting history alone would not make the credential safe.**
- **Files:** `backend/tests/test_security_repo_hygiene.py`, runbook.
- **Tests:** 4 hygiene tests. **Status: CODE FIXED / PRODUCTION PENDING.** Commit `fe633b5`. Remaining risk: the password stays valid until rotated.

### SEC-02 · High · Forgeable client IP defeats per-IP limits
- **Root cause:** `Dockerfile` ran uvicorn with `--proxy-headers --forwarded-allow-ips='*'`; uvicorn 0.25 then takes the *first* `X-Forwarded-For` entry, which the caller chooses.
- **Fix:** `--no-proxy-headers`; new `rate_limit.client_ip()` takes the entry `TRUSTED_PROXY_HOPS` places from the right (default 1), validates it as an IP, falls back to the socket peer, and optionally requires the peer to be inside `TRUSTED_PROXY_CIDRS`. An admin-only diagnostic (`GET /api/admin/diagnostics/client-ip`) lets the operator confirm the value on Render. Startup logs warn about `FORWARDED_ALLOW_IPS=*`, hops 0, wildcard CORS and a missing shared store.
- **Files:** `backend/Dockerfile`, `backend/rate_limit.py`, `backend/password_reset.py`, `backend/server.py`, `backend/admin_routes.py`, `render.yaml`.
- **Tests:** 9 in `test_security_auth.py` (forged entries ignored, 0/1/2 hops, CIDR guard, the original 200-request PoC now yields 1 bucket, per-client isolation, per-email limit across IPs, successful logins not counted, admin diagnostic). Mutation check: replacing `client_ip` with "first entry" makes the PoC test fail.
- **Before/after:** `docs/security/evidence/xff_poc_before.py` (202 buckets) vs `xff_poc_after_result.txt` (1 bucket, real client blocked).
- **Status: CODE FIXED / PRODUCTION PENDING** (Render's actual header layout must be confirmed: runbook A5). Commit `fe633b5`. Remaining risk: if Render places more than one proxy hop in front, `TRUSTED_PROXY_HOPS=1` makes users share one bucket (fail-safe for security, a nuisance for availability; the diagnostic detects it).

### SEC-03 · High · Per-process, partial auth limits; enumeration
- **Root cause:** in-memory limiter, no limit on register/Google, bcrypt skipped for unknown addresses.
- **Fix:** `rate_limit.py` (local sliding window + shared atomic counter in PostgreSQL via migration 023 `rate_limit_hit`); limits on login (per email and IP, failures only), register (per IP and global), Google sign-in (per IP, plus failed tokens), reset request/validate/confirm, verify, resend, password change/delete; login performs a dummy bcrypt for unknown or Google-only accounts. If the shared store fails, the failure is logged once a minute and counted, and the local layer still enforces. Hourly purge of expired sessions, tokens and counters (the audit found none for `user_sessions`).
- **Tests:** 10 in `test_security_auth.py` (register/Google/global limits, timing equaliser, restart persistence, store outage, repo without a store, concurrency: 40 calls against limit 7 pass exactly 7, purge) + 13 PostgreSQL tests (atomic counter under 40 simultaneous connections, window reset, refund, grants, RLS).
- **Status: PARTIALLY FIXED.** The shared layer needs migration 023; until then limits are per process (still better than before: register/Google are now limited). Residual: `POST /auth/register` still answers 409 for an existing address because the app shows that message; it is now rate limited (10 per hour per IP, 300 per hour overall) but remains an enumeration oracle. Commit `fe633b5`.

### SEC-04 · High · Email ownership never verified
- **Root cause:** registration accepts any address; admin = allow-listed address; Google sign-in reused any account with the same address.
- **Fix:** `email_verification.py`: link by email (token in the URL fragment, 256-bit, hash stored, single use, 48 h, newer link cancels older, bound to the address). `POST /auth/email/resend`, `POST /auth/email/verify`, `GET /verify-email` page (same pattern as password reset). Completing a password reset also proves the address. **Admin:** the address must be on `ADMIN_EMAILS` and either the account id is pinned in `ADMIN_USER_IDS` or the email is verified. **Google linking:** account created by Google signs in; password account with verified email signs in and keeps both methods; password account with an **unverified** email is *claimed*: its password and all sessions are discarded (progress kept). Existing learners are not locked out: password login does not require verification.
- **Files:** `backend/email_verification.py`, `backend/admin_routes.py`, `backend/server.py`, `backend/password_reset.py`, `backend/db/*`, `backend/migrations/023_security_hardening.sql`.
- **Tests:** 16 in `test_security_auth.py` (link flow, single use, stale address, expiry, resend limits, page headers, admin rules, squatter blocked from admin API, pre-registration attack neutralised, verified account not stripped, duplicates and case, legacy accounts still log in, reset proves ownership, registration survives missing migration or email provider).
- **Status: CODE FIXED / PRODUCTION PENDING:** needs migration 023 first, an email provider configured on Render, and `ADMIN_USER_IDS`. The existing admin account must be pinned (or verified) or admin access ends at deploy: runbook A4, A6. Commit `fe633b5`. Remaining risk: learners who registered with a password and later use Google lose that password (they can reset it).

### SEC-05 · Medium · bcrypt blocks the event loop
- **Fix:** `hash_password_async` / `verify_password_async` run bcrypt in `asyncio.to_thread` behind a semaphore (default 2, `BCRYPT_CONCURRENCY`); all five call sites and reset use them. Hash format and cost 12 unchanged; existing `$2b$12$` hashes verify unchanged (tested). Cost 12 reviewed: above OWASP's floor of 10, kept.
- **Benchmark** (`docs/security/evidence/bcrypt_event_loop_bench.py`, 8 cores): before, 8 concurrent logins stalled the event loop for **2,025 ms**; after, **6 ms**. Median login under that load is longer (635 ms vs 253 ms) because logins now queue two at a time instead of freezing everyone; a 0.5 vCPU instance will be slower in absolute terms.
- **Tests:** 3 (compatibility, ticker stall under 8 concurrent verifications < 120 ms, health checks stay fast during concurrent logins).
- **Status: FIXED AND TESTED.** Commit `fe633b5`.

### SEC-06 · Medium · PDF upload path
- **Fix:** read at most 8 MB + 1 byte, `%PDF-` required in the first KB (file name and declared type are ignored), parsing in a worker thread under a 20 s timeout and a 2-way semaphore, encrypted PDFs refused, per-user rate limit (free 10/h, pro 100/h); text import capped at 50,000 characters and rate limited.
- **Tests:** 5 (happy path with a real generated PDF, HTML/executable bytes refused with 415, name/type ignored, 8 MB limit, loop stays responsive and timeout works, rate limits).
- **Status: FIXED AND TESTED.** Not done: a crafted-PDF resource-exhaustion test against `pypdf` (no safe corpus available); the timeout bounds the damage to one worker thread. Commit `bbe22e3`.

### SEC-07 · Medium · Pro exam word lists exposed
- **Fix:** `exam_is_locked()` (tier from the server-side user, expiry applied) used by `GET /exams/{slug}` (no words, no progress; still returns `total_words`, `locked: true`, so the app's Unlock screen is unchanged), `GET /words?exam=` (403 `PRO_REQUIRED`), practice start (existing 402), and via `content_profile()` the mission, daily plan, Discover recommendations and learning paths, which now ignore a locked exam goal (the stored goal is kept).
- **Tests:** 11 (free/pro/lapsed-pro/unauthenticated, paging and filters cannot reach the list, recommendations, spoofed `tier`/header/query ignored).
- **Status: FIXED AND TESTED.** Commit `bbe22e3`. Remaining: individual word pages are still readable if their id is known (exam membership is metadata, not a list).

### SEC-08 · High · Unlimited paid AI usage
- **Fix** (`rate_limit.py`, `server.py`, `ai/tasks/semantic_search.py`): atomic allowances (shared counter + local), configurable with `RL_<NAME>[_FREE|_PRO]=limit[/window]`:

| Feature | Free | Pro | When used up |
|---|---|---|---|
| Visual capture scan | 3/day, 3/min | 30/day | 429 `QUOTA_EXCEEDED` (structured, with reset time and upgrade hint) |
| Semantic search | 150/hour | 1,500/hour | search still works as exact text search (`semantic_limited: true`) |
| AI dictionary fallback (`/lookup`, `/words/import`, `/practice/build`) | 20/day | 200/day | lookup answers `ai_limited`, import 429, practice build skips unknown words |
| AI Coach | 3/day (entitlements) | unlimited | 402 as before; now atomic |
| Translate / sentence feedback | 40 / 20 per hour | 400 / 200 | 429 / existing "limit reached" text |
| Visual import, text and PDF import, lookup, import, practice build, search | request-rate limits per student | | 429 |

  Plus: image must be a base64 data URL of PNG/JPEG/WebP/HEIC with matching magic bytes; `instruction` ≤ 300 characters; `max_words` validated; search `q` ≤ 200, `/words?search` ≤ 100, `offset` ≥ 0; unknown-word definitions and query embeddings are cached (repeat cost 0, other students reuse); visual-import candidates are whitelisted, length-capped and stripped of status/provenance/ids; a failed provider call refunds the allowance; usage is logged as hashed user reference + quota name + tier only.
- **Tests:** 33 of the 38 tests in `test_security_quotas.py` (the other 5 are SEC-06): normal free usage, exhaustion, pro limits, configurability, unauthenticated, invalid input costs nothing, refunds, request-rate vs daily, 20 concurrent scans → exactly 3 reach the provider, 10 parallel AI Coach calls → exactly 3, midnight-UTC reset, restart persistence via the shared store, store outage, cache reuse, degradation paths. PostgreSQL: 40 simultaneous connections vs limit 7 → exactly 7.
- **Status: CODE FIXED / PRODUCTION PENDING** (the shared layer needs migration 023; the per-process layer already applies). Commit `bbe22e3`. Residual: there is no account-wide daily spend cap or kill switch (roadmap).

### SEC-09 · Medium · Public API documentation
- **Fix:** `docs_url`, `redoc_url`, `openapi_url` are `None` unless `VOCABIST_ENV` is `development` or `test`; administrators read the schema at `GET /api/admin/openapi.json`. Every admin route remains independently protected (sweep).
- **Tests:** 10 in `test_security_hardening.py` (prod default 404 ×4, staging/prod/empty/other values stay off, dev/test on, admin routes 401 without token, schema still buildable) + 2 in `test_security_auth.py` (admin schema 403 for non-admin, 200 for admin).
- **Status: FIXED AND TESTED.** Code in `fe633b5`, tests in `09799da`. Operator must not set `VOCABIST_ENV=development` on Render.

### SEC-10 · Low · Security headers
- **Fix:** `apply_security_headers` on every response including refused requests: `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Strict-Transport-Security: max-age=31536000` (no `includeSubDomains`/preload on a shared host), `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, `Cache-Control: no-store` on `/api` JSON. The reset/verify pages keep their nonce CSP; audio keeps its immutable cache header.
- **Tests:** 3. **Status: FIXED AND TESTED** (whether Render's edge adds or strips headers is UNVERIFIED). Code `fe633b5`, tests `09799da`.

### SEC-11 · Low · CORS default `*`
- **Fix:** no CORS middleware unless `CORS_ORIGINS` lists origins; `*` must be explicit and never carries credentials. The reset/verify pages use same-origin requests.
- **Tests:** 3 (default none, listed origin only, explicit wildcard has no credentials). **Status: CODE FIXED / PRODUCTION PENDING:** the Render value of `CORS_ORIGINS` is unknown; if it is `*` it stays `*` (the startup log now warns). Code `fe633b5`/`09799da`, tests `09799da`.

### SEC-12 · Low · PostgREST filter built from user text
- **Fix:** `pgrst_quote()` / `like_contains()` quote and escape every value placed in an `or=`/`in.` filter string (search, graph lookup ids); `%`, `_`, `\` in the search are literal; search limited to 100 characters.
- **Tests:** 4 in `test_security_hardening.py`: 3 unit tests assert the exact filter string for hostile input (`x%,id.neq.0),(status.eq.DRAFT`). The pre-deployment review later ran them against a real PostgREST 16.7 (see `PRE_DEPLOYMENT_REVIEW.md` section 1.2): the old code could be made to return every word or fail to parse; the new code cannot.
- **Status: CODE FIXED / PRODUCTION PENDING:** post-deploy smoke test in runbook A5. Code `fe633b5`, tests `09799da`.

### SEC-13 · Medium · Test credentials committed
- **Verified:** the same weak student password appeared in `test_result.md`, `backend_test_p2.py`, `backend/tests/test_monetization.py`, `backend/tests/test_progress_insights_v2.py`; an admin QA password in `backend/tests/manual_admin_check.py`; operator/admin email in `test_result.md`, `memory/PRD.md`, two docs. It is in Git history (`844364c`, `4ddb2af`, `2ab3cff`, `37c0bf2`, `6558e11`, `a24f43c`, `d5cf7f0`). Whether the accounts exist in production is **UNVERIFIED**.
- **Fix:** values removed; scripts read `VOCABIST_TEST_EMAIL` / `VOCABIST_TEST_PASSWORD` (random per run in the pytest files); docs use `<TEST_EMAIL>`, `<ADMIN_EMAIL>`. A hash-based test (`LEAKED_SHA256`) fails if the password reappears in any tracked file without containing it.
- **Tests:** 3 in `test_security_repo_hygiene.py`. **Status: CODE FIXED / PRODUCTION PENDING:** the accounts must be deleted or their passwords changed (runbook A6). Commit `09799da`.

### SEC-14 · Low · Sessions and passwords
- **Fix:** chosen passwords need 8+ characters and not a common password (register, change, reset; app messages and tests updated; existing shorter passwords still log in); hourly purge of expired sessions/tokens/counters; Google claim revokes sessions; password change/delete rate limited.
- **Tests:** 9 in `test_security_auth.py`. **Status: PARTIALLY FIXED.** Not done: sliding/rotating sessions and a device list (new product features), breached-password lookup. Commit `fe633b5`.

### SEC-15 · Low · Reset deep link uses a custom scheme
- No code change. Safe mitigation needs Android App Links / iOS Universal Links, which require a controlled domain and hosted association files. **Status: UNRESOLVED (awaiting external action).** Mitigation in place: 30-minute single-use tokens; completing a reset revokes all sessions (the owner is signed out and notices). Runbook A9.

### SEC-16 · Low · Minor server issues
| Sub-item | Result |
|---|---|
| `audio_url_ok` followed redirects to any https host | https public hosts only, no IP literals/localhost/internal names/credentials/odd ports, redirects followed by hand (3) and re-checked each hop; tested |
| unbounded `_AUDIO_URL_CHECKS`, `_sentence_hits`, `_translate_hits` | audio cache bounded (2,000); the other two replaced by the shared limiter |
| `/words` offset not bounded | `offset` 0-100,000, `limit` 1-100 |
| Actions pinned by tag | all 7 distinct actions pinned to commit SHAs (resolved through the GitHub API) with the tag as comment |
| `packageManager: yarn` vs npm lockfile | field removed |
- **Tests:** 21 in `test_security_hardening.py`. **Status: PARTIALLY FIXED:** DNS names that resolve to private addresses are not blocked (needs a custom resolver). Commit `09799da`.

### SEC-17 · Info · Learner imports become published for everyone
- Not changed: publishing imported words immediately is a product decision documented in `docs/CONTENT_READINESS.md`; changing it would break "import then practise". Impact reduced by SEC-08 (daily allowance on the AI definition source, rate limits, whitelisted fields). **Status: PARTIALLY FIXED (accepted product risk).** Recommended: publish imports as REVIEW and let the learner practise their own word privately (roadmap).

## 3. Before/after evidence

| Evidence | Before | After |
|---|---|---|
| `xff_poc` (200 forged requests) | 202 rate-limit buckets | 1 bucket; the real client was blocked (`docs/security/evidence/xff_poc_after_result.txt`) |
| bcrypt, 8 concurrent logins | event loop stalled 2,025 ms | 6 ms (`bcrypt_event_loop_bench_result.txt`) |
| Route sweep without token | 117 × 401 | 120 × 401, public set unchanged (+ forged token: 120 × 401) (`route_auth_sweep_result.txt`) |
| `/docs`, `/redoc`, `/openapi.json` | 200 (118 paths, 42 admin) | 404 (production default) |
| Free user, `/exams/gre` | full word list | `words: []`, `locked: true`, `total_words` |
| Visual capture ×20 concurrent, allowance 3 | unlimited | 3 reach the provider |
| Local PostgreSQL | 130 tests skipped | 132 passed (including 13 new) |

## 4. Remaining risks

1. The leaked database password and test passwords are valid until an operator rotates/deletes them (SEC-01, SEC-13).
2. Until migration 023 is applied, limits and quotas are per process and verification emails are not issued.
3. Render's header layout is unconfirmed; `TRUSTED_PROXY_HOPS` must be verified with the new diagnostic.
4. No spend cap/kill switch on AI providers; no account-wide anomaly alerting.
5. Email-address enumeration through the register 409 message remains (rate limited).
6. Custom-scheme reset link (SEC-15) and DNS-level SSRF (SEC-16) remain.
7. Production RLS/grants/network restrictions are unverified; local verification only.
8. Not covered by this remediation (roadmap): performance items from the audit, offline, notifications, in-app purchase.
