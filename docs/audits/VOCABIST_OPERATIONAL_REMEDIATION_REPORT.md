# Vocabist — Operational Excellence & AI Platform Remediation Report

- **Date (UTC):** `2027-01-02`
- **Branch:** `fix/operational-excellence-remediation` (from `origin/main` `0ea95fb`)
- **Related Audit PR:** [PR #69](https://github.com/vocabl/Vocabist/pull/69) (`docs/audits/`)
- **Production Safety:** Zero production writes, migrations, routing changes, env changes, retries, publishes, or deployments.

---

## 1. Finding-to-Fix Matrix

| Finding | Severity | Root Cause | Fix Implemented | File(s) | Regression Test |
|---|---|---|---|---|---|
| **AUD-01** | **P0** | `add_note` recorded `result="succeeded"` before `store.add_note()` executed | Record `requested` via `audit_required` before insert; record truthful `succeeded` or `failed` outcome strictly after `store.add_note()` | `backend/admin_platform.py` | `test_aud01_and_aud03_truthful_outcome_audits_in_admin_platform` |
| **AUD-02** | **P0** | Protected AI routes called `_admin_audit(required=True)` directly, leaking `AdminStoreUnavailable` as HTTP `500` | Switched all 3 sites (`ai.protected.disable`, `ai.protected.routing`, `ai.protected.monitor`) to `_audit_required()`, returning HTTP `503 audit_unavailable` (fail-closed) | `backend/admin_routes.py` | `test_aud02_protected_ai_routes_use_audit_required_503` |
| **AUD-03** | **P1** | 5 platform mutations (`open_case`, `case_status`, `put_flag`, `create_announcement`, `_transition`) emitted only `requested` | Added truthful `succeeded` and `failed` outcome audit rows (with `version_conflict` / `store_unavailable` error tags) | `backend/admin_platform.py` | `test_aud01_and_aud03_truthful_outcome_audits_in_admin_platform` |
| **CR-01** | **P1** | `resolve_status` unconditionally returned `PUBLISHED` for `IMPORTED` words, bypassing quality/warning gates | Removed unconditional `IMPORTED` bypass so imported records pass warnings + `publish_readiness` and downgrade to `REVIEW` on issues | `backend/content_ingest.py` | `test_cr01_imported_cannot_bypass_warnings_or_quality_gates` |
| **AI-02** | **P1** | `run_speech`, `run_embedding`, and `run_rerank` recorded failures into the circuit breaker but never checked `health.allow_async` before calling providers | Added `await health.allow_async(spec.key)` guard before provider calls in all 3 methods | `backend/ai/gateway.py` | `test_ai02_circuit_breaker_checked_in_speech_embedding_rerank` |
| **JOB-05** | **P1** | `stop_background` (`engine.release`) and `list_job_views` (`recovery_sweep`) silently swallowed exceptions | Replaced bare `pass` with structured `log.warning(...)` (type name only, zero secrets) | `backend/ai/jobs.py` | `test_job05_no_silent_pass_in_lifecycle_handlers` |
| **AI-04** | **P2** | `settings/page.tsx` hardcoded `new Set(['nemotron-lightning', 'nemotron-bolt'])` instead of reading backend `m.protected` | Added `isProtectedModel(m)` checking `m.protected` dynamically with fallback set | `apps/admin-web/app/(admin)/settings/page.tsx` | `test_admin_web_ai04_dynamic_protected_and_ai05_badge_tones` |
| **AI-05** | **P2** | `ai/page.tsx` rendered `DEGRADED`/`RATE_LIMITED` model statuses as `unknown` badge tone | Mapped `DEGRADED` and `RATE_LIMITED` to `bad` tone with proper label | `apps/admin-web/app/(admin)/ai/page.tsx` | `test_admin_web_ai04_dynamic_protected_and_ai05_badge_tones` |

---

## 2. Documented Follow-Ups (Larger Refactors / Require Live DB or `NVIDIA_API_KEY`)

Not changed in this minimal safe PR to avoid unverified production behavior shifts:
- **AUD-04** (push RBAC domain filter into SQL before `offset`/`limit` on `admin_audit_unified`)
- **CR-02 / CR-03 / CR-04** (SQL-side `entry_type`/`quality` filtering, indexed canonical-key lookup replacing `_id_by_key()` full-bank reload, batched bulk approval)
- **JOB-01 / JOB-02 / JOB-03** (durable `embedding_jobs` store, JSONB `reject_codes` histogram, richer `http_status` diagnostics)
- **HL-01 / HL-04** (external uptime/5xx alerting on `/readyz`, explicit `CORS_ORIGINS=https://vocabist-admin.vercel.app` in Render Dashboard)
- **NVIDIA live benchmarks:** No `NVIDIA_API_KEY` exists in this VM; **no live inference results fabricated.** Candidates documented in `docs/audits/NVIDIA_MODEL_BENCHMARK.md` (PR #69): `nvidia/nemotron-3.5-decision-8b` (released `2026-12-15`, free endpoint), `nvidia/llama-3.1-nemotron-safety-guard-8b-v3` (English + Hindi, 23 categories), and `nvidia/nemotron-3.5-rerank-8b` (previously measured `0.807 → 0.944` MRR in `benchmark_summary.json`, not re-run here without API key).

## 3. Owner-Run Read-Only Production Queries

```sql
-- Generation jobs breakdown (Backup #6 had 63 rows)
SELECT status, stop_reason, count(*), sum(valid_count) AS valid, sum(invalid_count) AS invalid
FROM public.ai_generation_jobs GROUP BY status, stop_reason ORDER BY count(*) DESC;

-- Content review backlog breakdown (Backup #6 had 11,647 total words)
SELECT status, provenance, cefr, count(*)
FROM public.words GROUP BY status, provenance, cefr ORDER BY status, provenance, cefr;
```

## 4. Verification Summary
- `pytest -q backend/tests/test_operational_remediation.py backend/tests/test_prod_db_045_047.py backend/tests/test_pd01_migration_audit.py`
- `apps/admin-web`: `npm run lint && npm run typecheck && npm test`
- `scripts/secret_check.py --staged`
- PR CI (`backend-auth-tests.yml`, `postgres` PG16, `postgres17` PG17, `e2e-api`, `docker`, `Gitleaks`, `Vercel`)
