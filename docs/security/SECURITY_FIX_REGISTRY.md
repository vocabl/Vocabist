# Security fix registry

Traceability from the audit (`VOCABIST_AUDIT_2026-12-07.md`) to code, tests and commits.
"Production verified" is **No** everywhere: no production system was accessed.

| Finding | Original status | Original severity | Current status | Code fixed | Production verified | Commit | Operator action (runbook) |
|---|---|---|---|---|---|---|---|
| SEC-01 DB password in Git history | FAIL | Critical | CODE FIXED / PRODUCTION PENDING | Yes (source clean, guard tests) | No | `fe633b5` | A1, A2, A7 |
| SEC-02 Forgeable client IP | FAIL | High | CODE FIXED / PRODUCTION PENDING | Yes | No | `fe633b5` | A3, A5 |
| SEC-03 Per-process, partial auth limits; enumeration | FAIL | High | PARTIALLY FIXED | Yes (register 409 oracle remains, rate limited) | No | `fe633b5` | A3 |
| SEC-04 Email ownership never verified | FAIL | High | CODE FIXED / PRODUCTION PENDING | Yes | No | `fe633b5` | A3, A4, A8 |
| SEC-05 bcrypt blocks the event loop | FAIL | Medium | FIXED AND TESTED | Yes | No | `fe633b5` | deploy only |
| SEC-06 PDF upload path | PARTIAL | Medium | FIXED AND TESTED | Yes | No | `bbe22e3` | deploy only |
| SEC-07 Pro exam lists exposed | FAIL | Medium | FIXED AND TESTED | Yes | No | `bbe22e3` | deploy only |
| SEC-08 Unlimited paid AI usage | FAIL | High | CODE FIXED / PRODUCTION PENDING | Yes | No | `bbe22e3` | A3 |
| SEC-09 Public API documentation | FAIL | Medium | FIXED AND TESTED | Yes | No | `fe633b5` + tests `09799da` | A4 (do not set VOCABIST_ENV=development) |
| SEC-10 Security headers | FAIL | Low | FIXED AND TESTED | Yes | No | `fe633b5` + tests `09799da` | A5 (edge HSTS check) |
| SEC-11 CORS default `*` | PARTIAL | Low | CODE FIXED / PRODUCTION PENDING | Yes | No | `fe633b5`/`09799da` | A4 (CORS_ORIGINS value) |
| SEC-12 Filter built from user text | PARTIAL | Low | CODE FIXED / PRODUCTION PENDING | Yes (unit-tested, not against real PostgREST) | No | `fe633b5` + tests `09799da` | A5 (smoke search) |
| SEC-13 Test credentials committed | FAIL | Medium | CODE FIXED / PRODUCTION PENDING | Yes | No | `09799da` | A6 |
| SEC-14 Sessions and passwords | PARTIAL | Low | PARTIALLY FIXED | Yes (min 8, common list, purge); sessions rotation/device list not built | No | `fe633b5` | A3 |
| SEC-15 Custom-scheme reset link | PARTIAL | Low | UNRESOLVED (awaiting external action) | No | No | n/a | A9 |
| SEC-16 Minor server issues | PARTIAL | Low | PARTIALLY FIXED | Yes except DNS-level SSRF | No | `09799da` | none |
| SEC-17 Imports published for all | Info | Info | PARTIALLY FIXED (accepted product risk) | Reduced by SEC-08 | No | `bbe22e3` | none |

No finding ended as NOT REPRODUCED.

## Files by finding

| Finding | Files |
|---|---|
| SEC-01 | `backend/tests/test_security_repo_hygiene.py`, `docs/security/PRODUCTION_SECURITY_RUNBOOK.md`, `docs/SECURITY_INCIDENT_2026-12_DB_PASSWORD.md` |
| SEC-02 | `backend/Dockerfile`, `backend/rate_limit.py`, `backend/password_reset.py`, `backend/server.py`, `backend/admin_routes.py`, `render.yaml`, `backend/.env.example` |
| SEC-03 | `backend/rate_limit.py`, `backend/server.py`, `backend/password_reset.py`, `backend/db/supabase_repo.py`, `backend/db/base.py`, `backend/migrations/023_security_hardening.sql`, `.github/workflows/backend-auth-tests.yml` |
| SEC-04 | `backend/email_verification.py`, `backend/admin_routes.py`, `backend/server.py`, `backend/password_reset.py`, `backend/db/*`, migration 023 |
| SEC-05 | `backend/passwords.py`, `backend/server.py`, `backend/password_reset.py` |
| SEC-06 | `backend/server.py` (`extract_pdf`, `_extract_pdf_text`) |
| SEC-07 | `backend/server.py` (`exam_is_locked`, `content_profile`, `exam_detail`, `list_words`, mission/plan/discover/paths) |
| SEC-08 | `backend/rate_limit.py`, `backend/server.py`, `backend/ai/tasks/semantic_search.py` |
| SEC-09 | `backend/server.py`, `backend/admin_routes.py` |
| SEC-10 / SEC-11 | `backend/server.py` |
| SEC-12 | `backend/db/supabase_repo.py` |
| SEC-13 | `test_result.md`, `memory/PRD.md`, `backend_test.py`, `backend_test_p2.py`, `backend/tests/{manual_admin_check,test_monetization,test_progress_insights_v2}.py`, `docs/ADMIN_WEB_PLAN.md`, `docs/DEPLOYMENT.md` |
| SEC-14 | `backend/passwords.py`, `frontend/src/auth/passwordReset.ts`, `frontend/app/(auth)/{register,reset-password}.tsx`, `frontend/app/(tabs)/profile.tsx`, `frontend/tests/password-reset.test.mjs` |
| SEC-16 | `backend/server.py` (`safe_public_https_url`, `audio_url_ok`), `.github/workflows/*.yml`, `frontend/package.json` |

## Tests by finding

| Test file | Tests | Findings |
|---|---|---|
| `backend/tests/test_security_auth.py` | 47 | SEC-02, 03, 04, 05, 14 |
| `backend/tests/test_security_quotas.py` | 38 | SEC-08, SEC-06 |
| `backend/tests/test_security_entitlements.py` | 11 | SEC-07 |
| `backend/tests/test_security_route_sweep.py` | 15 | authentication/authorization baseline |
| `backend/tests/test_security_hardening.py` | 41 | SEC-09, 10, 11, 12, 16 |
| `backend/tests/test_security_repo_hygiene.py` | 7 | SEC-01, SEC-13 |
| `backend/tests/test_pg_security_hardening.py` | 13 (needs PostgreSQL) | SEC-03, 04, 08 (migration 023) |
| `frontend/tests/password-reset.test.mjs` (updated) | existing | SEC-14 |

Modified existing tests: `test_sentence_feedback_api.py` (limiter reset), `test_gateway_nvidia.py` (source window 1,200 -> 2,500 characters after `audio_url_ok` grew), `tests/conftest.py` (new: clears in-process counters/caches between tests). No test was disabled or weakened.
