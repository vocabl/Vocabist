# Security regression test report

Run: 2026-12-07, branch `security/remediation-2026-12`, sandbox with Python 3.11 / Node 22 (production image uses
Python 3.14). Nothing was run against production or any Supabase project. "Local PostgreSQL" is a throwaway
PostgreSQL 16.2 with pgvector, started for the test run and stopped afterwards.

## Results against the historical baselines

| Check | Audit baseline (2026-12-07, pre-fix) | Now | Notes |
|---|---|---|---|
| Frontend `tsc --noEmit` | clean | **clean** | scratch copy with `npm ci` |
| Frontend ESLint | clean | **clean** | |
| Frontend tests (`npm test`) | 168 / 168 | **168 / 168** | 4 assertions updated for the 8-character password rule (SEC-14) |
| Backend hermetic tests | 730 passed, 130 skipped, 11 failed | **890 passed, 143 skipped, 0 failed** | 159 new tests; the 10 legacy dual-write failures are excluded as in CI (`test_dual_write_failure_injection`), and the 1 failure was a missing `docs/` file in the audit's scratch copy. Also excluded as in CI: the ten live-HTTP legacy suites. |
| PostgreSQL integration tests | 130 skipped (no database) | **132 passed, 6 skipped** (+13 new) | 6 skips need the CI legacy-data fixture (`VOCABIST_PG_LEGACY_FIXTURE`); 2 `perf` tests deselected as in CI |
| `pip-audit` (50 pinned packages, `constraints.txt`) | no known vulnerabilities | **no known vulnerabilities** | no Python dependency changed |
| `npm audit` (lockfile, 892 packages) | 0 | **0** | no npm dependency changed |
| Authentication sweep | 117 / 117 protected operations -> 401 | **120 / 120 -> 401**, also 120 / 120 with a forged bearer token | 117 baseline + 3 new protected operations (`email/resend`, `admin/openapi.json`, `admin/diagnostics/client-ip`); public set unchanged |
| Secret scan, tracked files (`scripts/secret_check.py`) | no hits | **no hits** | |

Commands (from the repository root; the PostgreSQL ones need a local `*_test` database):
```
cd backend && DB_BACKEND=mongo python -m pytest tests -q --ignore=<legacy live-HTTP suites as in CI>
cd backend && VOCABIST_PG_TEST_DSN=postgresql://vocabist@127.0.0.1:5433/vocabist_test python -m pytest -q <the CI postgres list> -k "not perf"
cd frontend && npx tsc --noEmit && npx eslint . && npm test
python ../docs/security/evidence/route_auth_sweep.py     (from backend/)
```

## New tests (172)

| File | Tests | Covers |
|---|---|---|
| `test_security_auth.py` | 47 | SEC-02 (forged `X-Forwarded-For`, hop counts, CIDR guard, the audit PoC, per-IP/per-email limits), SEC-03 (register, Google, global limits, shared store, outage, concurrency), SEC-04 (verification flow, admin rules, Google linking, pre-registration attack, duplicates), SEC-05 (compatibility, event-loop stall), SEC-14 |
| `test_security_quotas.py` | 38 | SEC-08 and SEC-06: free/pro allowances, exhaustion, configuration, unauthenticated, repeated abuse, 20-way concurrency, midnight reset, restart persistence, store outage, refunds, input validation, PDF handling |
| `test_security_entitlements.py` | 11 | SEC-07: free, pro, lapsed pro, unauthenticated, paging/filter bypass, recommendations, spoofed tier |
| `test_security_route_sweep.py` | 15 | walks the route table: 401 without token, invalid/malformed/expired tokens, logout, admin 403 for ordinary users, claims in the request ignored, user A vs user B, public set is exactly the documented one |
| `test_security_hardening.py` | 41 | SEC-09, SEC-10, SEC-11 (fresh interpreter per configuration), SEC-12, SEC-16 |
| `test_security_repo_hygiene.py` | 7 | SEC-01, SEC-13 |
| `test_pg_security_hardening.py` | 13 | migration 023 in PostgreSQL: atomic counter incl. 40 simultaneous connections vs limit 7, windows, refunds, grants, RLS, backfill, purge, wrapper contract |

Mutation checks done by hand: replacing `client_ip` with "first `X-Forwarded-For` entry" makes the SEC-02 tests fail
(`test_sec02_forged_leftmost_entries_are_ignored`, `test_sec02_original_poc_bypass_is_closed`).

## Required scenarios

| Scenario | Where |
|---|---|
| Expired token | `test_expired_session_is_refused_and_so_is_a_deleted_user` |
| Invalid token / missing token | `test_invalid_or_malformed_tokens_are_refused_everywhere` (7 variants), sweep |
| User A reading user B | `test_user_a_never_sees_user_b_records`; existing `test_learning_sessions_api`, `test_progress_insights`, `test_paths_api`, `test_account_integrity` still pass |
| Admin-only operations | `test_every_admin_operation_refuses_an_ordinary_signed_in_user` (every `/api/admin/*` operation), `test_sec04_*admin*` |
| Account linking | `test_sec04_pre_registration_attack_is_neutralised_by_google_sign_in`, `..._does_not_strip_a_verified_password_account`, `..._google_created_accounts_are_verified_and_duplicates_are_refused` |
| Registration / Google rate limits | `test_sec03_registration_*`, `test_sec03_google_*` |
| Concurrent rate limiting | `test_sec03_concurrent_requests_cannot_exceed_a_limit`; PostgreSQL 40-connection test |
| AI quotas incl. concurrency and reset | `test_concurrent_requests_cannot_exceed_the_allowance`, `test_ai_coach_parallel_requests_cannot_beat_the_limit`, `test_quota_resets_at_midnight_utc` |
| Subscription entitlements | `test_security_entitlements.py`; existing `test_entitlement_security_api.py`, `test_pg_entitlements.py` |
| Password verification | `test_sec05_*`, existing `test_passwords.py`, `test_session_tokens.py` |
| 117-route sweep | `test_every_protected_operation_returns_401_without_a_token`, `evidence/route_auth_sweep_result.txt` |

## Local PostgreSQL verification of the database security model

`docs/security/evidence/run_rls_verification.py` ran the read-only queries of `docs/SUPABASE_SECURITY_VERIFICATION.md`
against the local database (migrations 001-023, Supabase default privileges reproduced): queries 1-6 returned no rows
(every table has RLS, no policies, no client-role privileges on tables, functions or sequences), query 5 returned only
`match_word_embeddings` with `search_path=""`, query 7 `raw = 0`, query 8 all `true`
(`evidence/rls_verification_local_result.txt`). This is **not** evidence about production.

## What was not tested

- Production anything: RLS and grants, Render headers and proxy layout, environment variables, email delivery, rotation status.
- (Real PostgREST was added by the pre-deployment review, `PRE_DEPLOYMENT_REVIEW.md` 1.2.) Real NVIDIA calls (the gateway is stubbed); real Google tokens (verification is stubbed); real Resend delivery.
- Behaviour on a 0.5 vCPU instance and on Python 3.14 (CI runs 3.14).
- Crafted malicious PDFs against `pypdf`; DNS rebinding for audio URLs.
- The legacy live-HTTP suites (`test_vocably_api`, `test_iter3_features`, `test_monetization`, `test_new_features`, `backend_test*.py`): they need a running server and, for SEC-13, were only edited to read credentials from the environment (syntax-checked).
- Mobile UI behaviour of the new 429/403 responses: the app already shows `detail.message` for object details, but no device test was run. The locked-exam screen was kept compatible (`locked: true`, `total_words`).
