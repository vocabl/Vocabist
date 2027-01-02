# Vocabist — Generation Jobs Audit

- **Audit date (UTC):** `2027-01-02`
- **Repository baseline:** `origin/main` `0ea95fb`
- **Production snapshot count (Backup #6, `53278619632`):** **`ai_generation_jobs`: 63 rows**, **`embedding_jobs`: 1 row**
- **Limitation:** Per-job failure rows, stop reasons, and error distributions in live production PostgreSQL are **not accessible from this VM** (no `VOCABIST_PROD_DB_URL` mounted). No jobs were retried, modified, or deleted.

---

## 1. Architecture & State Machine

- **Core files:** `backend/vocab_generation.py`, `backend/ai/jobs.py`, `backend/generation_job_store.py`, `backend/migrations/proposed/027_ai_generation_jobs.sql`, `backend/ai/embedding_jobs.py`.
- **Statuses:** `QUEUED`, `RUNNING`, `COMPLETED`, `PARTIAL`, `FAILED`, `CANCELLED`.
  - DB `CHECK` constraints enforce `valid_count <= requested_count` and `status <> 'RUNNING' OR worker_id IS NOT NULL`; `ai_job_cas` blocks transitions out of `COMPLETED`/`CANCELLED`.
- **Duplicate prevention (3 layers):**
  1. Per-loop `_create_lock()` + `_active_with_signature` (`ai/jobs.py:281-300`).
  2. Store invariant `DuplicateActive` (`generation_job_store.py:132-139, 252-259`).
  3. PostgreSQL partial unique index `ai_generation_jobs_one_active_per_settings` (`027:49-51`) + `Idempotency-Key` unique index (`027:53-55`).
- **Lease & orphan recovery:** `stale_after_s = 900.0s` (min `120s`), background sweep every `60s` (`VOCAB_GEN_SWEEP_S`), max `3` auto-recoveries (`max_auto_recoveries`), crash-safe `_adopt_pending` window (`pending_since - 60s`).
- **Retry & backoff:**
  - Gateway: `CHAT_RETRIES = 1`, `EMBED_RETRIES = 2`, `RETRY_BACKOFF_S = 0.8s` (exponential + jitter), `Retry-After` inline cap `5.0s`, skips provider after `2` 429s in one request.
  - Job engine: `max_consecutive_failures = 4`, `max_zero_yield_batches = 4`, `transient` backoff `2–30s`, `rate_limited` backoff `10–60s` (provider `Retry-After` floor capped at `300s`), `max_resumes = 5`, `max_runtime_s = 3600s`, `max_tokens_per_job = 2,000,000`.
  - Adaptive batch sizing: halves `size_cap` on `timeout`/`malformed_output`, regrows on success.

---

## 2. Error Classification & Reporting Gaps

| ID | Severity | Finding | Location |
|---|---|---|---|
| **JOB-01** | **HIGH** | **`embedding_jobs.py` has zero durability/recovery:** Fire-and-forget `asyncio.create_task` with no strong reference tracking, no lease/heartbeat, no recovery sweep, no retries, no cancellation, no duplicate prevention, and drops per-word/per-batch failure reasons. | `backend/ai/embedding_jobs.py:67, 152-159` |
| **JOB-02** | **HIGH** | **Validation reject codes discarded:** `BatchOutcome.reject_codes` is computed but **never persisted** on the job row — only the integer `invalid_count` is saved, hiding whether failures are CEFR/schema/duplicate/example-rule rejections. | `backend/vocab_generation.py:513, 613-615, 1449-1488` |
| **JOB-03** | **MEDIUM** | **Attempt diagnostics truncated/dropped:** `vocab_generation.error_text` keeps only `{model}:{reason}` (drops `http_status` and `detail`, 400-char cap); `diagnostics.error_text` caps at 200 chars. | `vocab_generation.py:209-217`, `diagnostics.py:56` |
| **JOB-04** | **MEDIUM** | **`BudgetExceeded` drops gateway attempt metadata:** Re-raised immediately without attaching `attempts`, `calls`, or `retries`. | `backend/ai/gateway.py:368-369` |
| **JOB-05** | **MEDIUM** | **Silent exception swallowing in lifecycle paths:** `list_job_views` swallows `recovery_sweep` errors and `stop_background` swallows `engine.release` errors without logging. | `backend/ai/jobs.py:267-271, 376-379` |
| **JOB-06** | **LOW** | **`PARTIAL` jobs leave `job["error"]` unset:** Only `last_error`, `stop_reason`, and `stop_detail` are populated. | `vocab_generation.py:1060-1063` |
| **JOB-07** | **LOW** | **`JobStoreUnavailable` omits root cause:** Returns only `type(e).__name__` in HTTP error payload. | `backend/admin_routes.py:941-944` |
| **JOB-08** | **LOW** | **Rate-limit model cooldown disabled by default:** `rate_limit_cooldown_s = 0.0` (can repeatedly hit a 429'd model across consecutive batches). | `vocab_generation.py:105-106` |

---

## 3. Prioritized Read-Only Diagnostics (For Owner on Live DB)

Run inside `BEGIN TRANSACTION READ ONLY;` via an approved read-only session to classify the 63 live jobs:

```sql
SELECT status, stop_reason, count(*), sum(valid_count) AS valid, sum(invalid_count) AS invalid
FROM public.ai_generation_jobs
GROUP BY status, stop_reason
ORDER BY count(*) DESC;
```

## 4. Recommended Fixes

1. **[P1]** Persist `reject_codes` counts (JSONB histogram) on `ai_generation_jobs` during `apply_batch`.
2. **[P1]** Log exceptions in `list_job_views` (`recovery_sweep`) and `stop_background` (`engine.release`) instead of swallowing silently.
3. **[P2]** Retain `http_status` in `vocab_generation.error_text` and attach attempt metadata when `BudgetExceeded` stops a run.
4. **[P2]** Add strong task tracking, cancellation, and per-batch failure summary to `embedding_jobs.py` (or reuse `CasJobStore` if batch embeddings scale up).
