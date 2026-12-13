# AI model health monitor

`backend/ai/monitor.py` tells an admin when a model endpoint becomes unavailable, overloaded, rate limited, or recovers. It is a
separate subsystem from routing: **monitor results never change routing, never open or close a circuit breaker, and never write a
vocabulary word.** The circuit breaker (`ai/health.py`) still decides, per request, whether a model is skipped.

Status of this feature: implemented on the Phase 2 branch, tested with a fake provider (mocked) and in CI. It has **not** been run
against a live provider by the tests; the only live evidence about the probe shape is the Phase 1 and smoke-run calls listed in
`docs/product/AI_MODEL_AUDIT_PHASE1.md`. It is not deployed.

## How a check works

NVIDIA's hosted API has no endpoint that says "this model is serving". `GET /v1/models` is a catalogue: in Phase 1 it omitted
Magpie and listed models that then answered HTTP 503, so it proves nothing about one model and is not used. Every check is a
**minimal inference probe** through the same provider adapter production uses (same key handling, error mapping, timeouts):

| Model kind | Probe | Output cap |
|---|---|---|
| chat, reasoning, vision | `Reply with: ok`, temperature 0 | 24 tokens (the model's 6,000-token generation floor is not applied) |
| translation (Riva) | `Translate to French: hello` | 24 tokens |
| embedding | one text, dimension check against the registry (a wrong size is a failure) | none |
| rerank | one query, two passages | none |
| speech (Magpie) | the text `ok` | none |

A probe never contains a vocabulary prompt, never touches the database, and never changes any setting. The probe timeout is the
model's own timeout capped at `AI_MONITOR_TIMEOUT_S` (default 30 s).

## Statuses

| Status | Meaning | Set by |
|---|---|---|
| `AVAILABLE` | last probe succeeded within `AI_MONITOR_DEGRADED_MS` (10 s) and the model is not recovering | success |
| `DEGRADED` | one or two transient failures, a slow answer, or recovering after a bad state | timeout, connection error, 5xx/503, malformed output, an unexpected 4xx; success slower than 10 s; the first success after a bad state |
| `UNAVAILABLE` | `AI_MONITOR_FAILURE_THRESHOLD` (3) consecutive transient failures, or HTTP 404/410 | transient failures; endpoint missing or retired |
| `RATE_LIMITED` | HTTP 429. `Retry-After` is a floor on the next check | one 429 |
| `AUTH_ERROR` | HTTP 401/403: a key problem, deliberately not "down" | one occurrence |
| `CONFIGURATION_ERROR` | missing key or unusable base URL | one occurrence |
| `UNKNOWN` | never checked, or checks switched off | initial |

A single transient failure never marks a model `UNAVAILABLE`. Recovery is not one lucky answer: from `UNAVAILABLE`,
`RATE_LIMITED`, `AUTH_ERROR` or `CONFIGURATION_ERROR` (and from a flaky `DEGRADED` that follows one of them) a model needs
`AI_MONITOR_RECOVER_SUCCESSES` (2) consecutive successes, shown as `DEGRADED` ("recovering") until then. The rules live in one pure
function, `transition()`.

## Intervals

Allowed: **30 s, 60 s (default) and 300 s**, globally and per model. 30 s is limited to **3 models** at a time (the API refuses a
fourth). By default a model is monitored when it is active, enabled and not experimental; experimental models (for example
Nemotron 3 Ultra) are off until an admin switches them on. Retired and blocked models are never monitored.

The scheduler wakes every 5 s and starts a check for each model that is due. The actual delay after a check is the interval with
+/-10 % jitter, doubled per consecutive failure beyond the first (capped at 300 s, never below the interval), and never shorter than
a provider's `Retry-After`. On first start the first checks are spread over up to 30 s instead of firing together. At most 4 probes
run at once and 2 per provider; a model is never checked twice at once (a second request gets HTTP 409 for a manual check).
Each probe has the timeout above. One crashing check is logged by class name and never stops the loop.

Cost at the defaults (about 7 monitored models, 60 s): roughly 10,000 probes a day of about 30 tokens, about 300,000 tokens per
day. That is why the monitor has its own daily budget.

## Token accounting

Every probe is a real provider call and is recorded as a usage event with task `model_health_check`, in its own file
(`usage_monitor.jsonl` beside `usage.jsonl`; pruned with the health history). At the default interval probes would otherwise
be most of the usage log and push application traffic out of the bounded reads behind the usage screen and Model Insights.

* it is **excluded** from the normal statistics (`GET /api/admin/ai/usage` totals, per-model and per-task detail) and reported under
  `monitoring` (probe count, failures, reported and estimated tokens);
* it counts against that task's **own** daily token budget, `MONITOR_DEFAULT_DAILY_TOKENS` (300,000) unless an admin sets
  `model_health_check` in `PUT /api/admin/ai/budgets` (0 removes the limit);
* a spent budget **pauses** probes (no provider call, one history line `skipped: budget_exhausted`, status unchanged, resets 00:00 UTC);
  it never marks a model unhealthy;
* tokens are the provider's figure when reported, otherwise an estimate flagged `estimated` (never added to reported figures).

## History and retention

Each check appends one line to `health.jsonl` in the AI state directory: UTC timestamp, model, provider, status, latency, HTTP
status, error category, a sanitized one-line summary (max 160 characters, key-shaped text and newlines removed, no headers or bodies),
consecutive failures, method (`inference_probe`), tokens, source (`scheduled` or `manual`). The latest state per model is in
`monitor_state.json`. Retention: **7 days and 1,000 records per model** (`AI_MONITOR_RETENTION_DAYS`, `AI_MONITOR_KEEP_PER_MODEL`),
pruned hourly. Timestamps are UTC ISO-8601.

History is file based, per instance. A PostgreSQL history table was considered and **not** added: it would need a new migration
(which would have to be applied to production) for a few days of low-volume data that the panel does not need to survive a
redeploy. If long-term history is wanted later, add a table `ai_model_health_checks(ts, model, status, latency_ms, http_status,
error_category, error, consecutive_failures, tokens_total, source)` with an index on `(model, ts)` and a rollback that drops it;
that is a proposal only and nothing in this repository creates it.

## Deployment requirements and multi-instance limits

* The scheduler runs only when `AI_MONITOR_SCHEDULER=1` is set on the instance. Without it nothing runs in the background and the
  panel works on manual checks only (the panel says so).
* State is per instance (files). **Exactly one instance may run the scheduler.** A file lock stops two workers that share a disk;
  it cannot coordinate instances with separate disks, so two scheduler instances would each probe every model (double the tokens,
  two diverging histories) and an admin request reaching the other instance would show its state, not the scheduler's.
* **Render** (`render.yaml`): one instance; the backend recognises Render by its `RENDER` variable. `AI_MONITOR_SCHEDULER` is
  **not** set in `render.yaml`, so the scheduler does not run unless the owner sets it on the service; until then only manual
  checks happen. The state directory is `/tmp` with no persistent disk: every deploy or restart resets statuses to `UNKNOWN`,
  clears the history and the monitor's settings, and resets the daily budget counters (they are seeded from the usage log in
  the same directory).
* **Cloud Run** (`deploy/cloud-run/deploy.ps1` sets `--max-instances 5`, `--min-instances 0`): not supported for the scheduler. A
  scale-to-zero instance does not run a background loop between requests, and several instances would each have their own state.
  Use `--min-instances 1 --max-instances 1` if the monitor must run there. The same per-instance limit applies to the circuit
  breaker, the daily token budgets and the usage log; see `ARCHITECTURE.md`. The admin API says this in a `scope` field and the panel
  repeats it. Distributed consistency is **not implemented** and is not claimed.
* A manual check works on any instance, goes through the backend (the browser and the mobile app never call a provider), and is rate
  limited to one per model per 5 s and 20 per minute (HTTP 429 with `Retry-After`).

## Admin API (all require an admin session)

| Endpoint | Purpose |
|---|---|
| `GET /api/admin/ai/monitor` | settings, scheduler state, one row per monitored model |
| `GET /api/admin/ai/monitor/history?model=&limit=` | newest first; `limit` 1-500; unknown model 404 |
| `POST /api/admin/ai/monitor/{model}/check` | "Check now": 404 unknown, 400 retired or blocked, 409 already running, 429 rate limited |
| `PUT /api/admin/ai/monitor/settings` | `{enabled?, default_interval_s?}`; unknown fields 422; interval not 30/60/300 400 |
| `PUT /api/admin/ai/monitor/{model}` | `{enabled?, interval_s?}`; the 4th model at 30 s is refused |

Settings changes and manual checks are logged on `vocabist.admin` with the admin id, never a key. Responses contain no credentials.

## Admin screens

Web admin: AI platform, **Model health** tab. Mobile admin: AI Model Health (control center, AI section). Both show model, provider,
status badge (unavailable, auth and configuration errors in red; degraded and rate limited in amber), last checked, latency,
consecutive failures, sanitized last error, last success, monitoring on/off and interval, and **Check now**. The web tab also shows
per-model history and a banner naming failing models. Neither calls a provider directly.

## Environment variables

See `ENVIRONMENT.md`: `AI_MONITOR_SCHEDULER`, `AI_MONITOR_FAILURE_THRESHOLD`, `AI_MONITOR_RECOVER_SUCCESSES`,
`AI_MONITOR_DEGRADED_MS`, `AI_MONITOR_TIMEOUT_S`, `MONITOR_DEFAULT_DAILY_TOKENS`, `AI_MONITOR_RETENTION_DAYS`,
`AI_MONITOR_KEEP_PER_MODEL`.

## Known limitations

* A probe proves the endpoint answered a tiny request; a model can still fail on a long vocabulary prompt (Phase 1: Ultra and
  Lightning timeouts at 90 s). Latency of the probe is not the latency of generation.
* Probes spend free-tier requests, so a rate-limited key can be pushed further by monitoring; the 5 s/20 per minute manual limit,
  the 4-at-once cap and the daily monitor budget bound that.
* Not mobile-device tested; the web and mobile screens are covered by component and unit tests only.


## Durable state (H-1, migration 029)

With the database state backend (production after migration 029 and the H-1 release): monitor settings are saved settings
(`monitor:global`, `monitor:model:<key>`, versioned and audited); per-model state is `ai_monitor_state`; history is
`ai_monitor_history` (7 days, 1,000 per model, pruned hourly by every instance); probe usage is `ai_usage_events` with scope
`monitor`; each probe reserves 64 tokens against the `model_health_check` budget first (a spent budget pauses probes without a
provider call). Scheduler leadership is the `monitor-scheduler` lease (60 s TTL): one scheduler across instances, taken over
by another instance after a crash. An instance that cannot renew the lease (database unreachable) stops scheduling at its
next 5 s tick; probes already running finish, and each needs its own database reservation. Each check saves only its own
model's state row, so a manual check on one instance and the scheduler on another never overwrite each other. The local
file mode (tests, development) keeps the files described above. The scheduler stays off until the owner sets
`AI_MONITOR_SCHEDULER=1`.

## Auto-Pinger switch

With `AI_MONITOR_SCHEDULER` unset, the admin switch `monitor:global.scheduler_enabled` (default off) decides whether
automatic checks run; `1` forces them on and `0` forces them off. Only the PostgreSQL lease holder probes. Details,
backoff and the admin view: `ADMIN_DIAGNOSTICS_BUDGETS_AND_AUTO_PINGER.md`.
