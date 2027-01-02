# Vocabist — Content Review & Publication Gate Audit

- **Audit date (UTC):** `2027-01-02`
- **Repository baseline:** `origin/main` `0ea95fb`
- **Production snapshot count (Backup #6, `53278619632`):** **`words`: 11,647**, **`content_audit_log`: 3,678**, **`content_prereviews`: 5**, **`pronunciation_drills`: 1,032**, **`listening_exercises`: 385**, **`scenarios`: 681**, **`word_comparisons`: 433**.
- **10,877-word backlog note:** The exact figure `10,877` does **not** appear in repo files (likely observed live in Admin 2.0 UI; consistent with `11,647` total words minus ~770 published/archived). Live per-status / per-CEFR / per-reason breakdown requires a read-only SQL query on production. **No content was approved or published.**

---

## 1. Workflow & Publication Gates

- **Statuses:** `DRAFT`, `REVIEW`, `PUBLISHED`, `ARCHIVED`.
- **Provenances:** `CURATED`, `AI_GENERATED`, `IMPORTED`, `ADMIN_CREATED`.
- **Human-review requirement:** `AI_GENERATED` words are blocked with `AI_NOT_REVIEWED` unless `reviewed=True` is sent or `human_reviewed` is already truthy (`content_quality.py:444-446`). `PATCH /vocabulary/{id}` refuses setting `human_reviewed` directly (`422`, `admin_routes.py:1191-1192`).
- **Pre-review (`admin_prereview.py`):** Outcomes `ready_for_human_review`, `needs_correction`, `uncertain`, `blocked`. Never edits, approves, or publishes; `human_review_required: True` always.
- **Exam review:** `admin_routes.py:2258-2277` blocks `to_status="approved"` (`409 approval_requires_persisted_review`), forcing the Migration 047 persisted review flow.
- **Duplicate detection:** Canonical key uniqueness (`DUPLICATE_CANONICAL_KEY`), generation-time inflection/accent-folded dedup, and pre-review fuzzy definition matching (`SequenceMatcher > 0.92`).

---

## 2. Bottlenecks & Unsafe Approval Paths

| ID | Severity | Type | Finding | Location |
|---|---|---|---|---|
| **CR-01** | **HIGH** | **Unsafe path** | **`IMPORTED` bypasses quality & review gates:** `resolve_status` unconditionally assigns `PUBLISHED` to `IMPORTED` words without running `publish_readiness` or human review. | `backend/content_ingest.py:45-46` |
| **CR-02** | **HIGH** | **Bottleneck** | **`GET /vocabulary/review` capped at 1,000 rows for post-filters:** Filtering by `entry_type` or `quality` loads only the newest 1,000 rows and filters in Python — on a ~10,877-word backlog, ~9,877 older items are unreachable via those filters! | `backend/admin_routes.py:1075-1100` |
| **CR-03** | **HIGH** | **Perf bottleneck** | **Full-bank index reload per request:** `_id_by_key()` calls `repo.load_all_words_minimal()` (all 11,647 words!) on every review list, detail, PATCH, approve/publish, and bulk-approve call. | `admin_routes.py:1081, 1121` |
| **CR-04** | **MEDIUM** | **Perf bottleneck** | **Sequential N+1 DB calls in bulk actions:** `bulk_approve` / `bulk_reject` (`BULK_MAX = 100`) execute sequential `get_word` + `set_word_status` + `get_exam_slugs` calls inside a loop. Clearing 10,877 words requires ≥109 manual bulk requests. | `admin_routes.py:210, 2171-2235` |
| **CR-05** | **MEDIUM** | **Safety gap** | **Single request-level `reviewed: true` in `bulk_approve`:** Approves up to 100 `AI_GENERATED` words with one boolean without checking per-word inspection or pre-review status. | `admin_routes.py:2171-2209` |
| **CR-06** | **MEDIUM** | **Workflow gap** | **Direct `DRAFT -> PUBLISHED` allowed:** `_publish_one` blocks only `ARCHIVED`; it does not require passing through `REVIEW`. | `admin_routes.py:1941-1960` |
| **CR-07** | **MEDIUM** | **Throughput cap** | **Pre-review throughput ceiling:** `MAX_PER_RUN = 10`, `RUN_BUDGET_S = 240s`, `STOP_AFTER_FAILURES = 2`, `_in_review`/`_done` capped at `1,000` rows, loads all published words into memory per run. | `backend/admin_prereview.py:26-29, 54, 72, 78` |

---

## 3. Prioritized Read-Only Backlog Query (For Owner on Live DB)

```sql
SELECT status, provenance, cefr, count(*)
FROM public.words
GROUP BY status, provenance, cefr
ORDER BY status, provenance, cefr;
```

## 4. Prioritized Recommendations

1. **[P1 — Safety]** Route `IMPORTED` words through `publish_readiness` and downgrade to `REVIEW` on any blocking issue (or require explicit owner flag).
2. **[P1 — Scalability]** Push `entry_type` and `quality` filtering into PostgreSQL SQL (indexed columns / cursor pagination) instead of capping at `limit=1000` in Python.
3. **[P1 — Latency]** Cache or query canonical-key collisions directly via SQL (`SELECT id FROM public.words WHERE canonical_key = ANY($1)`) instead of reloading all 11,647 rows on every admin request.
4. **[P2 — Throughput]** Batch `get_exam_slugs()` once per bulk request and consider increasing pre-review throughput safely after verifying Bolt/Super VL stability.
