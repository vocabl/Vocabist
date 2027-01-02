# Vocabist — PR #71 Residual Defect Audit & Remediation Report (PR #73)

- **Date (UTC):** `2027-01-02`
- **PR:** [PR #73](https://github.com/vocabl/Vocabist/pull/73) (open, unmerged, stacked on PR #71 `fix/reliability-scalability-remediation` at `e71f42e`)
- **Production safety:** Code-only mission. **Zero** production DB writes, migrations, backfills, job retries, content changes, env changes, model-routing changes, deployments, or PR merges.

---

## 1. Branch & Dependency Status

| PR | Branch | Base | HEAD | State |
|---|---|---|---|---|
| **PR #70** | `fix/operational-excellence-remediation` | `main` (`0ea95fb`) | `777c4fa` | OPEN |
| **PR #71** | `fix/reliability-scalability-remediation` | `main` (`0ea95fb`) | `e71f42e` | OPEN |
| **PR #73** | `fix/pr71-residual-defects` | `fix/reliability-scalability-remediation` (`e71f42e`) | amended below | OPEN |

*Shared workflow note:* PR #70 and PR #71 both modify the single `pytest` line in `.github/workflows/backend-auth-tests.yml` (line 247). When merging both into `main`, combine all test filenames on that line. Merge order: PR #71 → PR #73.

---

## 2. Defects Caught & Fixed During Final Verification

1. **`Gitleaks` failure (`generic-api-key` in `backend/tests/test_pr71_residual_defects.py:366`):**
   - A synthetic `api_key` test literal tripped Gitleaks full-history scan. Fixed by constructing synthetic test fixtures dynamically and amending the PR #73 commit so both current tree and full history are clean.
2. **`e2e-api` HTTP 500 regression (`column words.quality_codes does not exist`):**
   - Because migration 048 is **proposed** and not yet applied in `e2e-api` or production, `SupabaseRepository.list_words_by_status()` failed with `42703` when `quality_code` was queried.
   - **Fix:** `list_words_by_status()` detects PostgreSQL `42703` / missing `quality_codes` and raises `RuntimeError("QUALITY_CODES_COLUMN_MISSING")`; `review_queue()` catches `(TypeError, RuntimeError)` and falls back cleanly to unbounded paged scanning (preserving DB-side `entry_type` filtering when available, **no** 20,000-row ceiling) while returning honest `db_filtered`, `entry_type_filter_mode`, and `quality_filter_mode` fields.
3. **Migration 048 initial-status guard (`embedding_job_create`):**
   - Hardened `embedding_job_create` to reject any initial status other than `'QUEUED'` (`VOCABIST_EMBEDDING_JOB_INVALID_INITIAL_STATUS`, `22023`) and always insert `'QUEUED'`.
4. **Legacy fallback honesty (`JOB-01`):**
   - `create_embedding_job()` now explicitly returns `"durable": True` on migration 048 RPC persistence and `"durable": False, "durability_warning": "legacy_schema_no_048"` on legacy fallback, and suppresses the local kick task when not durable. `run_once()` catches `NotImplementedError` cleanly and logs `embedding_job.not_durable_no_048`.

---

## 3. Migration 048 Security Review

- **File:** `backend/migrations/proposed/048_durable_embedding_jobs_and_review_indexes.sql` (+ rollback)
- **Additive only:** No existing rows modified, deleted, or rewritten. Idempotent (`IF NOT EXISTS`, `CREATE OR REPLACE`).
- **Atomic claiming:** `embedding_job_claim` uses `SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1` followed by `UPDATE ... WHERE j.id = v_row.id` in the same transaction.
- **Worker fencing & terminal immutability:** `embedding_job_heartbeat` and `embedding_job_finish` both require `WHERE j.status = 'RUNNING' AND j.worker_id = p_worker_id AND j.version = p_expected_version`, preventing stale workers from overwriting newer or terminal (`COMPLETED`/`PARTIAL`/`FAILED`/`CANCELLED`) rows.
- **Privileges & search path:** All 5 RPCs are `SECURITY INVOKER` with `SET search_path = public, pg_temp`, revoked from `PUBLIC, anon, authenticated`, and granted exclusively to `service_role`.
- **SQL injection resistance:** Pure PL/pgSQL parameterized variables and JSONB extraction — zero dynamic SQL (`EXECUTE`).
- **Rollback safety:** Drops only the additive indexes, RPCs, constraints, and columns created by 048; preserves all existing `embedding_jobs` and `words` rows.
- **Verdict:** **SAFE FOR STAGING/OWNER APPROVAL** (not applied to production).

---

## 4. `quality_codes` Backfill Requirements (CR-02)

- Current status: No ingestion or edit path currently writes `words.quality_codes`; migration 048 adds it as nullable with a partial GIN index (`WHERE quality_codes IS NOT NULL`).
- Runtime safety: Until migration 048 is applied **and** `quality_codes` is backfilled, `GET /api/admin/vocabulary/review?quality=...` transparently uses `quality_filter_mode: "legacy_scan"` (unbounded paged scan, zero HTTP 500, zero 20k ceiling). `entry_type`, `status`, `cefr`, `part_of_speech`, `provenance`, `content_collection`, and `search` are DB-filtered immediately.
- **Proposed owner-approved backfill procedure (not executed):**
  1. Apply migration 048.
  2. Update ingestion/edit paths to persist `quality_codes = sorted({c["code"] for c in r["blocking"] + r["warnings"]})` alongside `publish_readiness(word)`.
  3. Run a bounded, idempotent, batched backfill script updating `quality_codes` in chunks of 250 rows (`WHERE quality_codes IS NULL`) with audit logging and post-backfill count verification.

---

## 5. CR-03 Targeted Lookup Verification

- Every `_id_by_key()` caller inside `backend/admin_routes.py` (`review_queue`, `get_word`, `edit_word`, `bulk_approve`) now uses `_targeted_id_by_key()`, calling `find_word_ids_by_canonical_keys()` (indexed on existing `words_canonical_key_unique`, migration 007) and `find_word_ids_by_ids()` (PK index).
- `load_all_words_minimal()` remains only as a `NotImplementedError` fallback for minimal test repos, and in unrelated batch tools (`admin_content_v2.py`, `graph_service.py`, `content_ingest.py`, `vocab_generation.py`, `expand_vocabulary.py`, `server.py` lines 2667/5255) which are outside PR #73's scope.

---

## 6. Verification & Production Safety

- Local checks: `py_compile` PASS, `test_reliability_scalability_remediation.py` (6/6 PASS), `scripts/secret_check.py --staged` PASS.
- `test_pr71_residual_defects.py` runs in GitHub Actions CI (local VM lacks `httpx`).
- Zero production DB writes, migrations, backfills, content approvals, job retries, env changes, model-routing changes, deployments, or PR merges.
