# Vocabist — Reliability & Scalability Remediation Report

- **Date (UTC):** `2027-01-02`
- **Branch:** `fix/reliability-scalability-remediation` (from `origin/main` `0ea95fb`)
- **Independent of unmerged PRs:** PR #69 (`audit/ai-platform-operations-admin2`) and PR #70 (`fix/operational-excellence-remediation`) are open and unmerged; this branch is based directly on `origin/main` (`0ea95fb`) with zero hidden dependency on unmerged PR #70.
- **Database migrations:** **None required.** Zero production DB writes, migrations, routing changes, env changes, or deployments.

---

## 1. Findings Fixed (7 / 7)

| Finding | Root Cause | Fix Implemented | File(s) |
|---|---|---|---|
| **AUD-04** | Non-`super_admin` audit queries filtered `source == "admin"` rows **after** `offset`/`limit`, yielding short/empty pages; LIKE wildcards on `action` were unescaped; `order("at")` lacked tie-breaker | Escaped `\`, `%`, `_` in `action` LIKE filter + added `.order("source_id", desc=True)` tie-breaker; bounded batch fetch filters authorized rows **before** slicing `[offset:offset+limit]` | `backend/admin_platform_store.py`, `backend/admin_platform.py` |
| **CR-02** | `GET /vocabulary/review` hard-capped `entry_type`/`quality` post-filters at `1,000` rows, hiding older backlog items beyond row 1,000 | Replaced single `limit=1000` fetch with bounded paged scan (`POST_PAGE=1000`, `POST_MAX_SCAN=20_000`) while keeping API contract intact | `backend/admin_routes.py` |
| **CR-03** | `GET /vocabulary/{word_id}` called `_id_by_key()` **twice** per request (2× full 11,647-word bank loads) | Fetched `id_by_key` **once** and reused it across `_validate()` and `publish_readiness()` | `backend/admin_routes.py` |
| **CR-04** | `bulk_approve` and `bulk_reject` issued sequential N+1 `repo.get_word(wid)` and per-word `repo.get_exam_slugs()` calls inside loops | Hoisted `repo.find_words_by_ids(word_ids)` (1 chunked query) and `repo.get_exam_slugs()` (1 query) — reducing **200 reads → 2 reads** for a 100-word `bulk_approve` | `backend/admin_routes.py` |
| **JOB-01** | `embedding_jobs.py` inserted nonexistent `task`/`mode` columns into `public.embedding_jobs` (`009`), silently swallowed by `supabase_repo.py`; `asyncio.create_task` dropped task references | Added `_db_job_row()` stripping non-table columns before insert, retained strong references in `_BG_TASKS` with `add_done_callback`, logged structured warnings in `supabase_repo.py`, and re-raised on `create_embedding_job` | `backend/ai/embedding_jobs.py`, `backend/db/supabase_repo.py` |
| **JOB-02** | `BatchOutcome.reject_codes` was populated in `BatchPersister.persist()` but never stored on the job record in `apply_batch()` | Aggregated `out.reject_codes` into `j["reject_codes"]` following the existing `duplicate_breakdown` pattern | `backend/vocab_generation.py` |
| **JOB-03** | `error_text()` dropped `http_status` and `detail` from attempt diagnostics; `BudgetExceeded` re-raised in `gateway.py` without attaching prior `attempts`/`calls`/`retries`/`skipped` | Preserved `http_status` per attempt and safe `detail` in `error_text()` (400-char cap); attached `attempts`/`calls`/`retries`/`skipped`/`skipped_info` to `BudgetExceeded` before re-raising | `backend/vocab_generation.py`, `backend/ai/gateway.py` |

## 2. Query / Performance Impact
- `bulk_approve` (100 words): **200 read queries → 2 read queries** (`find_words_by_ids` + `get_exam_slugs`), while keeping per-word validation and `set_word_status` audit logging intact.
- `bulk_reject` (100 words): **100 read queries → 1 read query** (`find_words_by_ids`).
- `get_word`: **2 full-bank minimal loads → 1 load**.
- `review_queue` (`entry_type`/`quality` filters): scans beyond the old `1,000`-row cap up to `20,000` rows.

## 3. Production Safety Confirmation
- Zero production database writes, migrations, content approvals, job retries, env changes, routing changes, or deployments.
- `CONTENT_AUDIO_TTS` remains `False`; Lightning/Bolt protections, FSRS-6, XP (`+10`/`+2`), entitlement RPCs, and custom auth untouched.
