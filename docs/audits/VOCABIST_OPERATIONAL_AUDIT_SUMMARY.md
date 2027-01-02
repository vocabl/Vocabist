# Vocabist — Operational Audit Summary (Executive Report)

- **Audit date (UTC):** `2027-01-02`
- **Repository baseline:** `origin/main` `0ea95fb` (PRs #57–#67 merged; Migrations `045`–`047` applied & verified)
- **Production snapshot reference:** Backup #6 (`53278619632`, `94` tables, `words: 11,647`, `ai_generation_jobs: 63`, `content_audit_log: 3,678`, `content_prereviews: 5`, `users: 134 / 1,543 XP`, `profiles: 108 / 1,543 XP`).
- **Safety:** Strictly read-only audit. Zero production writes, routing changes, retries, publishes, migrations, or deployments performed.
- **Detailed reports:**
  - [`AI_PLATFORM_AUDIT.md`](./AI_PLATFORM_AUDIT.md)
  - [`GENERATION_JOBS_AUDIT.md`](./GENERATION_JOBS_AUDIT.md)
  - [`CONTENT_REVIEW_AUDIT.md`](./CONTENT_REVIEW_AUDIT.md)
  - [`PLATFORM_HEALTH_AUDIT.md`](./PLATFORM_HEALTH_AUDIT.md)
  - [`ADMIN_AUDIT_LOG_VERIFICATION.md`](./ADMIN_AUDIT_LOG_VERIFICATION.md)
  - [`NVIDIA_MODEL_BENCHMARK.md`](./NVIDIA_MODEL_BENCHMARK.md)

---

## Executive Answers (9 Points)

1. **Best currently working models:** `nvidia/nemotron-3.5-super-vl-120b-a12b` (88.6 vocab gen, 9/9 vision, 1M ctx, OpenMDW-1.1), `nvidia/riva-translate-4b-instruct-v2` (91.5 chrF, user-turn prompt + 5s timeout), `nvidia/nemotron-3.5-embed-1b` (0.807 MRR, 2048-d), and `nvidia/nemotron-3.5-lightning-30b-a3b` (protected fallback). `nemotron-3.5-bolt-e4b` scored 88.3 in benchmarks but needs a live ping to confirm recovery from its `2026-12-13` HTTP 400 `DEGRADED` status.
2. **Best new NVIDIA candidates:**
   - **`nvidia/nemotron-3.5-decision-8b`** (released `2026-12-15`, free endpoint, commercial-ready): ideal for fast rubric scoring, triage, routing, and escalation.
   - **`nvidia/llama-3.1-nemotron-safety-guard-8b-v3`** (9 languages incl. **Hindi**, 23 safety categories, commercial-ready): strong for Community/Raman moderation.
   - **`nvidia/nemotron-3.5-rerank-8b`** (already in registry as experimental; **+0.137 MRR** boost `0.807 → 0.944`).
3. **Failed / degraded / retired endpoints:** 5 retired models return HTTP 410 (`kimi-k3`, `gpt-oss-20b`, `nemotron-embed` v1, `nemotron-super`, `muse-glimmer`). `nemotron-bolt` had HTTP 400 `DEGRADED` (`vocabulary_generation` quarantined only). `minimax-m3.1-flash` & `glm-5.3-flash` = `NO_RESPONSE`; `kimi-k3.1-pro` = `SERVER_ERROR`. Live ping verification requires `NVIDIA_API_KEY` (not in VM).
4. **Generation-job failure breakdown:** Backup #6 shows `63` `ai_generation_jobs` and `1` `embedding_jobs`. Per-job SQL failure rows require live read-only DB access (query provided in `GENERATION_JOBS_AUDIT.md`). Code audit found **no durable recovery/retries on `embedding_jobs.py`**, **dropped `reject_codes`** on `ai_generation_jobs`, **missing `http_status`/`detail` in `error_text`**, and **silent exception swallowing** in `recovery_sweep`/`engine.release`.
5. **Content-review bottlenecks:** Backup #6 has `11,647` words (`3,678` audit log rows, `5` prereviews). Exact live distribution of the `10,877`-word backlog requires the read-only SQL query in `CONTENT_REVIEW_AUDIT.md`. Code bottlenecks: **`GET /vocabulary/review` post-filters cap at 1,000 rows** (hiding older backlog items), **`_id_by_key()` reloads all 11,647 words on every admin request**, sequential N+1 DB calls in bulk actions, and **`IMPORTED` unconditionally bypasses quality/review gates**.
6. **Platform-health issues:** `/healthz` (`200`) checks liveness only; **zero APM/error alerting** (no Sentry/OTel/Prometheus); single **`0.5c-512mb`** Render container runs FastAPI + `ffmpeg` + 12 MB payloads + asyncio loops + full-bank memory loads; `CORS_ORIGINS` defaults to `"*"`.
7. **Audit-log integrity:** DB schema (`045`–`047`) is **strong** (append-only triggers, `security_invoker` unified view, least-privilege `service_role` grants, secret scrubbing). Code defects found: **`add_note` writes `succeeded` before DB insert (`AUD-01`)**, protected AI audit failures escape as HTTP `500` instead of `503` (`AUD-02`), 5 platform mutations lack outcome rows (`AUD-03`), and post-query RBAC filtering skews audit pagination (`AUD-04`).
8. **New Android APK needed?** **No** for the current Admin 2.0 backend/web rollout. **However, `expo-updates` is NOT installed and `eas.json` has no OTA channels** — so **any future mobile change requires a new Android APK** unless OTA is configured first.
9. **Highest-priority fixes (ranked by impact):**
   1. **[P0]** Fix `add_note` premature `succeeded` audit (`admin_platform.py:406-408`) & protected AI `500 → 503` (`admin_routes.py:689,751,918`).
   2. **[P0]** Run live `nemotron-bolt` ping + live read-only SQL queries for the 63 jobs and 10,877-word backlog.
   3. **[P1]** Close `IMPORTED` review-gate bypass (`content_ingest.py:45-46`) and replace `limit=1000` post-filter + full-bank `_id_by_key()` reload in `admin_routes.py` (unlocks full backlog & cuts 512 MB RAM spikes).
   4. **[P1]** Check `health.allow_async` before `run_speech`/`run_embedding`/`run_rerank` in `gateway.py`.
   5. **[P1]** Persist `reject_codes` on `ai_generation_jobs` and add basic uptime/5xx alerting on `/readyz`.
   6. **[P2]** Read `m.protected` dynamically in `settings/page.tsx`, fix `DEGRADED`/`DISABLED` badge tones, and pilot `nemotron-3.5-decision-8b` + `llama-3.1-nemotron-safety-guard-8b-v3` + `nemotron-3.5-rerank-8b` on an isolated benchmark.

---

## Post-Remediation Status Addendum (`2027-01-02`, post-PRs #68, #70, #71, #73)

> [!NOTE]
> The findings above are preserved as the **historical pre-remediation audit baseline** taken at `origin/main` `0ea95fb`. The table below reflects the actual merged status after PR #70 (`b89df30`), PR #71 (`f780a8d`), PR #73 (`370af9e`), and PR #68 (`5a649d4`).

| Finding | Status | Merged Evidence |
|---|---|---|
| **AUD-01** (`add_note` premature success) | **Fixed (code merged)** | PR #70 (`b89df30`) — `requested → DB insert → succeeded/failed` |
| **AUD-02** (Protected AI audit `500 → 503`) | **Fixed (code merged)** | PR #70 (`b89df30`) — `_audit_required()` fails closed with HTTP `503` |
| **AUD-03** (Missing platform mutation outcomes) | **Fixed (code merged)** | PR #70 (`b89df30`) — truthful outcome rows on all 5 mutations |
| **AUD-04** (Audit pagination & RBAC) | **Fixed (code merged)** | PR #71 (`f780a8d`) — escaped LIKE wildcards, `source_id` tie-breaker, pre-slice RBAC filtering |
| **CR-01** (`IMPORTED` review-gate bypass) | **Fixed (code merged)** | PR #70 (`b89df30`) — unconditional bypass removed in `content_ingest.py` |
| **CR-02** (`review_queue` 1,000/20,000 scan cap) | **Fixed (code merged); backfill pending owner** | PR #71 + PR #73 (`370af9e`) — DB-side `entry_type`/`quality_code` filters, `POST_MAX_SCAN` removed, graceful fallback when migration 048 is unapplied |
| **CR-03** (Full-bank `_id_by_key()` loads) | **Fixed in `admin_routes.py` (code merged)** | PR #73 (`370af9e`) — `_targeted_id_by_key()` uses indexed `canonical_key`/PK lookups |
| **CR-04** (Bulk review N+1 DB calls) | **Fixed (code merged)** | PR #71 (`f780a8d`) — batched `find_words_by_ids` + hoisted `get_exam_slugs()` |
| **JOB-01** (Durable embedding jobs) | **Code merged; migration 048 unapplied** | PR #73 (`370af9e`) — atomic DB RPCs, leases, fenced CAS, backoff, cursor resume; proposed migration `048` requires owner approval |
| **JOB-02** (`reject_codes` dropped) | **Fixed (code merged)** | PR #71 (`f780a8d`) — persisted in `vocab_generation.py:apply_batch()` |
| **JOB-03** (`error_text` & `BudgetExceeded` diagnostics) | **Fixed (code merged)** | PR #71 + PR #73 (`370af9e`) — `http_status`, safe `detail`, diagnostic counters, Bearer/key/DSN redaction |
| **JOB-05** (Silent `except: pass` in lifecycle) | **Fixed (code merged)** | PR #70 (`b89df30`) — structured `log.warning` |
| **AI-02** (Circuit breaker on async tasks) | **Fixed (code merged)** | PR #70 (`b89df30`) — `health.allow_async` checked in `run_speech`, `run_embedding`, `run_rerank` |
| **AI-04 / AI-05** (Admin web protected flag & badges) | **Fixed (code merged)** | PR #70 (`b89df30`) — dynamic `m.protected` and `bad` tone for `DEGRADED`/`RATE_LIMITED` |
| **Live `nemotron-bolt` ping & live SQL breakdowns** | **Owner-action / Open** | Requires live `NVIDIA_API_KEY` and read-only production DB credentials (not available in VM) |
| **Uptime/5xx alerting on `/readyz`** | **Open / Deferred** | Owner infrastructure decision |
| **Proposed Migration `048` & `quality_codes` backfill** | **Owner-action (Unapplied)** | Strictly proposed; do not apply without explicit owner approval |
| **Admin env bootstrap (`ADMIN_ROLES`, `ADMIN_IN_APP_ROLES`)** | **Owner-action** | Keys added as `sync: false` in `render.yaml` (PR #68, `5a649d4`); keep `ADMIN_IN_APP_ROLES` disabled until D-16 approved |
| **Expo OTA (`expo-updates`)** | **Open / Deferred** | Not installed; future mobile changes require a new Android APK |
