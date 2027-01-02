# Vocabist — Platform Health & Observability Audit

- **Audit date (UTC):** `2027-01-02`
- **Repository baseline:** `origin/main` `0ea95fb`
- **Live read-only probes executed:**
  - `GET https://vocabist-api-staging.onrender.com/healthz` → **`HTTP 200`** `{"status":"ok"}`
  - `GET https://vocabist-admin.vercel.app/` → **`HTTP/2 307`** → `/login` (`HTTP/2 200`)

---

## 1. Health Endpoints vs Real Subsystem State

| Endpoint | Checks | Blind Spots |
|---|---|---|
| `GET /healthz` (`server.py:5557`) | Liveness only (`{"status":"ok"}`) | Does **not** check DB, AI provider, job loop, memory, or `ffmpeg`. Returns `200` even if every dependency is down. |
| `GET /readyz` (`server.py:5565`) | DB `count_collection("topics")` (5s timeout), `nvidia_configured` bool, `_ai_state.ready()` (5s timeout) | Non-gating on `ai_state` (intentional so learner flows stay up). Does **not** probe `NVIDIA_API_KEY` validity, circuit-breaker states, stalled jobs, or `embedding_jobs`. |
| Admin Web `/api/health` | Surfaces `/healthz`, `/readyz`, `/api/admin/providers/readiness`, `/api/admin/ai/models` | Service error logs are not exposed by backend (`health/page.tsx:70`). |

---

## 2. Background Workers & Resource Constraints (`render.yaml`, `backend/Dockerfile`)

- **No external worker process, queue broker, or cron service** — single Render web container (`vocabist-api-staging`, `0.5c-512mb`, `singapore`, 1 uvicorn worker).
- **In-process `asyncio` tasks in `_lifespan`:**
  1. `ai.jobs.start_background(repo)` — generation job recovery sweep (`60s`).
  2. `ai.monitor.start_background()` — model health monitor (**OFF** unless `AI_MONITOR_SCHEDULER=1` or DB `scheduler_enabled=true`).
  3. `ai.embedding_jobs` — fire-and-forget `asyncio.create_task` (no lease, no recovery).
  4. FastAPI `BackgroundTasks` for verification/reset emails.
- **External cron:** `public.purge_expired_sessions()` relies on Supabase `pg_cron` (outside repo; verify live schedule).

---

## 3. Findings & Severity

| ID | Severity | Finding | Location |
|---|---|---|---|
| **HL-01** | **HIGH** | **No APM, error tracking, or alerting:** Zero Sentry, Datadog, OpenTelemetry, Prometheus metrics, or webhook alerts. Provider outages, high 5xx rates, or stalled jobs go unnoticed unless an admin manually checks `/health`. | Repo-wide |
| **HL-02** | **HIGH** | **512 MB RAM ceiling risk:** Single `0.5c-512mb` container runs Python 3.14 + FastAPI + `ffmpeg` pipes + up to 12 MB request bodies + in-process asyncio loops + full 11,647-word bank loads (`_id_by_key()`). Risk of OOM restarts during concurrent visual capture + admin bulk ops. | `render.yaml:19`, `server.py` (`max_body_size=12MB`) |
| **HL-03** | **MEDIUM** | **No `AI_MONITOR_SCHEDULER` / `ADMIN_ROLES` check in `/readyz`:** `/healthz` returns `200` even if `ADMIN_ROLES` is misconfigured (locking out all admins) or `ai_monitor` scheduler is disabled. | `server.py:5557-5583`, `render.yaml` |
| **HL-04** | **MEDIUM** | **Default `CORS_ORIGINS="*"`:** Permissive fallback if unset in hosting env (bearer tokens only, no cookies, so CSRF risk is low on native API, but should be pinned to `https://vocabist-admin.vercel.app` when web-only). | `render.yaml:62`, `server.py:6311` |
| **HL-05** | **LOW** | **Single-instance assumption unenforceable at runtime:** `ai/deployment.py` checks env vars only; cannot detect accidental horizontal scaling. | `backend/ai/deployment.py:46-72` |
| **HL-06** | **LOW** | **Naming hazard:** Live production-Supabase-connected Render service is named `vocabist-api-staging`, repeatedly risking confusion with isolated staging. | `render.yaml:16` |

---

## 4. Prioritized Recommendations

1. **[P1 — Alerting]** Wire lightweight error/uptime alerting (e.g., external uptime probe on `/readyz` + Sentry free tier or structured log drain alert on `event: "unhandled_error"` and HTTP `5xx`).
2. **[P1 — Reliability]** Eliminate `_id_by_key()` full-bank memory loads (`CR-03`) to reduce RAM spikes inside the 512 MB container; consider upgrading to 1 GB RAM before heavy concurrent traffic.
3. **[P2 — Hygiene]** Verify Supabase `pg_cron` schedule for `public.purge_expired_sessions()` and confirm `CORS_ORIGINS` / `ADMIN_ROLES` in Render Dashboard.
