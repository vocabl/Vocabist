# Admin AI management guide

Two admin surfaces exist and both are kept (no third one): the **mobile admin** (`frontend/app/admin/`) for changes, and the
**web admin** (`apps/admin-web`, page **AI platform**) for reading. Both call the same backend API; every endpoint requires an
admin session (`ADMIN_EMAILS`, optionally `ADMIN_USER_IDS`), so a hidden button is never the protection. The web proxy only
forwards `/api/admin/*` and the AI page sends only GET requests. No screen or response contains a provider key.

## Mobile admin

| Screen | Shows | Can change |
|---|---|---|
| Providers & Models | lifecycle, family, capabilities, benchmark (metric, basis, date), latency, reliability, timeout, notes | enable/disable a model (not a retired or blocked one); ping |
| Task Routing | per task: primary, fallbacks, timeouts, retry/fallback/validation policy, override or default | reorder, add, remove models; "Use default routing". Each save is confirmed, validated against the server's rules first, and the server's refusal is shown |
| AI Usage | requests, success/failure/fallback rate, rate-limit events, retries, reported vs estimated tokens, per-model detail, cost note | set a daily token limit per task |
| Provider readiness | AI inference providers (status, capabilities, endpoint hosts, last successful call, model counts), circuit state per model, and the existing other-services readiness | nothing |
| Benchmark | latest completed run (id, date, calls, link) and per-model results | nothing |

## Web admin: AI platform (`/ai`)

Tabs Models, Routing, Usage, Providers & health, **Model health**, Benchmark. Routing and budgets are read-only (changed in the mobile
admin); the Model health tab can run a check, switch monitoring and change its interval (`MONITORING.md`). Errors show an error state, never stale or invented data.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/admin/ai/providers` | providers with status, capabilities, endpoints, last health check, model counts |
| `GET /api/admin/ai/models` | the registry view (all fields in `MODEL_REGISTRY.md`) |
| `POST /api/admin/ai/models/{key}/toggle`, `/ping` | enable/disable (409 for retired or blocked), live probe |
| `GET`/`PUT /api/admin/ai/routing` | chains with detail and policy; validated override |
| `GET /api/admin/ai/usage` | aggregate (superset of the previous response) |
| `GET /api/admin/ai/health` | circuit state and last status per model |
| `GET`/`PUT /api/admin/ai/budgets` | per-task daily token budgets |
| `GET /api/admin/ai/monitor`, `/monitor/history`; `POST /monitor/{model}/check`; `PUT /monitor/settings`, `/monitor/{model}` | model health monitor (`MONITORING.md`) |
| `GET /api/admin/ai/benchmark` | committed benchmark evidence, read-only |

Routing and budget changes are logged (`vocabist.admin`) with the admin's id and never the key.

## Reading the numbers

Benchmark figures are Phase 1 measurements on Vocabist's prompts. "Not measured" means no test exists, not that the model is
bad. "Available" means a real call succeeded; the panel never shows a status it did not observe. Experimental models answer on the
provider's hosted endpoint but are off by default and in no default route.
