# Durable AI operational state in PostgreSQL (H-1): design

Status: **implemented on branch `feat/h1-durable-operational-state` (draft PR), not applied or deployed.** Migration 029 is
proposed; the production procedure is `docs/ai/H1_PRODUCTION_MIGRATION_AND_ROLLBACK_RUNBOOK.md`. Section 14 records where the
implementation refines or departs from this design. (025 and 026 are taken by proposed files, 027 is applied, 028 was found
not to be needed.)

Evidence labels: **CODE** read at `main` `f78be94` plus PR #5 (`fix/ai-ops-audit-followups`); **TEST** pinned by
`backend/tests/test_h1_state_characterization.py` (local, mocked); **WORKFLOW/DB** protected production audit; **RECORD**
GitHub deployment record; **UNVERIFIED** not observable with the available access.

---

## 1. Executive summary

All AI operational state except generation jobs lives in JSON files under `/tmp/vocabist-ai-state` or in process memory. A
Render deploy or restart starts a new container with an empty `/tmp`, so admin settings revert to code defaults and daily
budgets start again from zero, without any error. Budgets are also soft under concurrency (check, call, then count) and fail
open when the files cannot be read or written.

Recommendation: make **Supabase PostgreSQL the authoritative store** for configuration, usage, budget counters, model runtime
state, the circuit breaker and monitor state, through a small set of tables written **only** by `SECURITY DEFINER` functions,
with an **atomic reserve / settle budget ledger** around every provider attempt. Keep caches and genuinely transient counters in
memory. Fail **closed** on database errors; never fall back to files in production. One additive migration (029) and six
implementation phases; phases 1-3 remove the budget risk.

---

## 2. H-1 root cause and impact

Root cause (**CODE**): `backend/Dockerfile` line 34 sets `VOCABIST_AI_STATE_DIR=/tmp/vocabist-ai-state`; `render.yaml` declares no
persistent disk; `ai/state_store.py` keeps every setting in `config.json` and every usage event in `usage.jsonl` /
`usage_monitor.jsonl` there; `ai/budget.py` rebuilds today's counters from those logs at the first check of the day.

Confirmed failure modes (**TEST** unless stated):

| # | Failure | Evidence | Impact |
|---|---|---|---|
| F1 | Admin settings vanish on a new container | `test_admin_settings_vanish_on_a_new_state_directory`: routing, model toggles, budgets and monitor settings gone; routing equals `DEFAULT_ROUTING` | routing and model choices silently revert; disabled models become routable again |
| F2 | Daily budgets restart at zero | `test_daily_budget_counters_restart_at_zero` | a task can spend its daily budget again after each deploy or restart |
| F3 | Concurrent calls overshoot | `test_concurrent_calls_overshoot_a_budget`: limit 100, 10 left, two checked calls of 50 end at 190 | overspend equal to all calls in flight at the limit |
| F4 | A malformed `config.json` reads as empty, and the next write makes the loss permanent | `test_a_malformed_config_file_reads_as_empty_and_the_next_write_drops_the_rest` (`_read_json` returns the default on any error; every provider call then rewrites the file) | silent data loss without any restart |
| F5 | Admin toggles and runtime status share one record | `test_runtime_status_and_admin_toggles_share_one_record`; `gateway._update_status` writes after **every** call and computes `failure_count` from a read taken before the lock (CODE) | hot rewrites of the admin file; lost increments |
| F6 | Usage write errors are swallowed | `test_usage_write_errors_are_swallowed`; `_seed` also ignores read errors (CODE) | budgets fail open; usage silently missing |
| F7 | Circuit breaker is process memory | `test_the_circuit_breaker_is_process_memory` | a restart retries dead endpoints; no sharing between instances |
| F8 | Monitor state, history and settings live in `/tmp` | CODE (`monitor_state.json`, `health.jsonl`, `config.json["monitor"]`) | statuses back to UNKNOWN, history empty after a deploy |
| F9 | No durable audit of AI setting changes | CODE: only the `vocabist.admin` stdout logger | who changed routing or a budget cannot be reconstructed |

Production context: Render deployed `f78be94` manually on 2026-12-11 (**RECORD** 8467441795), which wiped this state; saved
production overrides are therefore very likely the code defaults now (inference, **UNVERIFIED**). Migration 027 covers only
generation jobs (**WORKFLOW/DB** run 48749705200).

---

## 3. Current state inventory

Files and functions inspected: `ai/state_store.py` (every function), `ai/budget.py`, `ai/usage.py`, `ai/insights.py`,
`ai/monitor.py`, `ai/health.py`, `ai/gateway.py` (`_update_status`, `_with_retry`, `run_*`), `ai/router.py`
(`configured_chain`, `resolve_chain`, `validate_chain`), `ai/registry.py` (`is_enabled`, `merge_state`), `ai/jobs.py`,
`ai/embedding_jobs.py`, `ai/deployment.py`, `admin_routes.py` (AI routes), `server.py` (`_lifespan`), `password_reset.py`
(limiters), `db/supabase_repo.py` (RPC pattern, `_ai_job_*`), `generation_job_store.py`, migrations 019, 024 and 027,
`tools/prod_migrate.py`, `.github/workflows/prod-db-migrations.yml`, `backend/Dockerfile`, `render.yaml`,
`deploy/cloud-run/deploy.ps1`, `docs/RENDER.md`, `docs/DEPLOYMENT.md`.

Startup and seeding (**CODE**): `state_store.configure()` runs at import, creates the directory, and seeds nothing; every reader
substitutes a default when a file is missing **or unreadable** (`_read_json`). There is no "state missing" signal anywhere.

| State | Current storage | Readers / writers | Required durability | Sensitivity |
|---|---|---|---|---|
| Routing overrides | `config.json` `routing` | `set_routing` / `router.configured_chain`, `routing_view` | durable, audited | internal config |
| Model enable/disable | `config.json` `models.*.enabled` | toggle route / `registry.is_enabled`, `merge_state` | durable, audited | internal config |
| Model runtime status | `config.json` `models.*` (status, latency, failure_count, last_error) | `gateway._update_status` / `/ai/models`, `/ai/health` | durable latest value | sanitised telemetry |
| Admin budgets | `config.json` `budgets` | `set_budget` / `budget.limit_for` | durable, audited | internal config |
| Env budgets | environment | deployment / `limit_for` | already durable | config |
| Daily counters | memory, seeded from usage files | `budget.add` / `check`, `status` | **durable, atomic** | accounting |
| Application usage | `usage.jsonl` | `usage.record` / `aggregate`, `insights`, `_seed`, `forget_user_usage` | durable, 90 days | links to user, admin, job ids |
| Monitor usage | `usage_monitor.jsonl` (PR #5) | `usage.record` / `aggregate()["monitoring"]`, `_seed` | durable counters, 7 days raw | telemetry |
| Circuit breaker | memory | gateway / gateway, `/ai/health` | shared, expiring | internal |
| Monitor settings | `config.json` `monitor` | settings routes / `resolved_settings` | durable, audited | internal config |
| Monitor state | `monitor_state.json` | `check_model`, `tick` / `overview` | durable latest | internal |
| Monitor history | `health.jsonl` | `append_health` / history route | 7 days, 1,000 per model | sanitised telemetry |
| Scheduler leadership | `monitor.lock` (`fcntl`) | `Monitor.start` | shared lease | internal |
| Manual-check limits, translation cache, store-selection cache | memory | their modules | **stay in memory** | internal / content |
| Generation jobs | PostgreSQL (027) | `ai/jobs` | done | admin data |
| Embedding jobs | `embedding_jobs` table, file fallback on error | `embedding_jobs.py` | durable; remove the file fallback | admin data |
| Auth rate limiters | memory | `password_reset` | out of H-1 scope (follow-up) | security |

Detailed inventory:

| # | State | Location today | Written by | Read by | Reset behaviour | Required durability | Concurrency | Retention | Classification | Survive restart / deploy / multi-instance |
|---|---|---|---|---|---|---|---|---|---|---|
| S1 | Routing overrides | `config.json` `routing.<task>` | `PUT /ai/routing` → `state_store.set_routing` | `router.configured_chain`, `routing_view` | lost on deploy | **Durable** | rare admin writes; lost update possible | forever + audit | internal config | yes / yes / yes |
| S2 | Model enable/disable | `config.json` `models.<key>.enabled` | `POST /ai/models/{key}/toggle` | `registry.is_enabled`, `merge_state` | lost | **Durable** | rare | forever + audit | internal config | yes / yes / yes |
| S3 | Model runtime status (status, last_success, last_error, failure_count, last_latency_ms) | `config.json` `models.<key>.*` | `gateway._update_status` after every call | `/ai/models`, `/ai/health`, `merge_state` | lost | Durable, best effort | **hot**: every provider call | latest value only | internal telemetry; `last_error` sanitised | yes / yes / shared is useful |
| S4 | Task budgets (admin) | `config.json` `budgets.<task>` | `PUT /ai/budgets` → `set_budget` | `budget.limit_for` | lost | **Durable** | rare | forever + audit | internal config | yes / yes / yes |
| S5 | Task budgets (environment) | `AI_TOKEN_BUDGET_<TASK>`, `MONITOR_DEFAULT_DAILY_TOKENS` | deployment | `budget.limit_for` | n/a | already durable (env) | n/a | n/a | config | yes |
| S6 | Daily token counters | memory `budget._c` seeded from usage logs | `budget.add` | `budget.check`, `/ai/budgets` | lost; reseeded from files that are also lost | **Durable, atomic** | **high**: every call; must be atomic | per day; history kept with usage | internal accounting | yes / yes / yes |
| S7 | Application usage events | `usage.jsonl` (unbounded) | `usage.record` | `usage.aggregate`, `insights`, `budget._seed`, `forget_user_usage` | lost | **Durable** | high write rate, append-only | 90 days proposed | contains `user_id`, `admin_id`, `job_id` (personal data link) | yes / yes / yes |
| S8 | Monitor usage events | `usage_monitor.jsonl` (PR #5; before: in `usage.jsonl`) | `usage.record(task=model_health_check)` | `aggregate()["monitoring"]`, `_seed` | lost | Durable counters; raw events optional | up to ~10,000/day at defaults | 7 days raw, counters 90 days | internal telemetry | yes / yes / yes |
| S9 | Circuit breaker per model | memory `health.breaker._state` | gateway `record_success/failure`, `allow` | gateway, `/ai/health` | lost | **Shared with expiry**; not long-term | hot; half-open probe slot needs atomic claim | minutes; ignored after expiry | internal | optional / optional / **yes** |
| S10 | Monitor settings (global, per model) | `config.json` `monitor` | `PUT /ai/monitor/settings`, `/ai/monitor/{key}` | `monitor.resolved_settings` | lost | **Durable** | rare | forever + audit | internal config | yes / yes / yes |
| S11 | Monitor per-model state (status, counters, next_due) | `monitor_state.json` | `Monitor.check_model`, `tick` | `overview`, scheduler | lost | Durable | scheduler + manual checks | latest | internal | yes / yes / yes |
| S12 | Monitor history | `health.jsonl` | `append_health` | `/ai/monitor/history` | lost | Durable with retention | append | 7 days, 1,000 per model | sanitised telemetry | yes / yes / yes |
| S13 | Monitor scheduler leadership | `monitor.lock` (`fcntl`) + `Monitor._task` | `Monitor.start` | `scheduler_view` | released on exit | **Shared lease** | exactly one holder | n/a | internal | n/a / n/a / **yes** |
| S14 | Monitor manual-check rate limits | memory `Monitor._manual_last`, `_manual_times` | `manual_check` | same | lost | Per instance acceptable | low | 60 s | internal | no / no / acceptable per instance |
| S15 | Translation cache | memory `gateway._translation_cache` | `run_translation` | same | lost | **Not required** (cache) | n/a | 7 days TTL | content | no |
| S16 | Job-store selection cache | memory `jobs._store_cache` | `get_store` | same | lost (re-probed) | not required | n/a | n/a | internal | no |
| S17 | Generation jobs | PostgreSQL `ai_generation_jobs` (027); files only as fallback | `ai/jobs` | same | **durable** | done | CAS + leases | forever | admin data | **yes** (027) |
| S18 | Embedding jobs | Supabase `embedding_jobs` table, file fallback (`embedding_jobs.py` lines 59-62, 83-86) | `create_embedding_job` | admin API | durable when the database write works | already durable | low | forever | admin data | yes; review the file fallback (section 7) |
| S19 | Login and password-reset rate limiters | memory `password_reset.SlidingWindowLimiter` | auth routes | auth routes | lost | Out of scope for H-1 (security control; per instance) | | 15-60 min | security | noted as follow-up |

Hidden state found during the investigation: **S3** (runtime status inside the admin config file, rewritten on every call),
**S18** (embedding jobs' file fallback), **S19** (auth rate limits, separate from AI).

---


---

## 4. Recommended architecture and options compared

| Option | What it is | For | Against | Verdict |
|---|---|---|---|---|
| A. Tables with application-side transactions | Python reads a row, decides, writes back | familiar | the API reaches Supabase through PostgREST (`supabase-py`), which gives **no multi-statement transaction** across HTTP calls, so read-decide-write races again; would need a direct pooled connection the API does not have today | rejected |
| B. Tables written only by atomic SQL functions (RPC) | each operation is one `rpc()` call = one transaction with row locks | atomic budgets and compare-and-swap over the existing access path (`db/supabase_repo._ai_job_rpc`, proven by 027); least privilege (no direct table writes) | more SQL to review and test | **chosen for all durable state** |
| C. Hybrid: B plus memory for transient state | caches with short TTL; manual-check limits; translation cache | no database round trip for reads on every request | caches can be up to 5 s stale across instances | **chosen**: B for anything that must survive or be shared, memory only for caches and per-instance throttles |
| D. Render persistent disk | keep files | no code change | paid feature; still one instance; no atomic budget, no audit, nothing for Cloud Run | rejected |
| E. Redis | external counters | fast | new infrastructure and secret; volatile by default; audit and retention still need PostgreSQL | rejected |

Service boundaries after the change: a new `ai/state_backend.py` is the only module that talks to the store. It exposes
`settings`, `ledger`, `usage`, `model_runtime` and `monitor` interfaces with a PostgreSQL implementation (production) and a file
implementation (tests and local development only). `ai/state_store.py`, `ai/budget.py`, `ai/usage.py`, `ai/health.py` and
`ai/monitor.py` call those interfaces. Admin routes keep their URLs, bodies and authorization; there are only additions (409 on a
stale write, an audit read).

The design targets the declared single instance but does not depend on it: budgets, settings and the breaker stay correct with
several instances, and the scheduler uses a database lease.

---

## 5. Proposed schema

Principles: few tables with clear ownership; every write through `ai_*` functions; append-only where possible; one row per
counter key so updates can lock a single row; JSONB only for settings values whose shape the API already validates.

### 5.1 Settings and audit (S1, S2, S4, S10)

```sql
CREATE TABLE public.ai_settings (
    key         TEXT PRIMARY KEY CHECK (key ~ '^(routing|model|budget|monitor):[a-z0-9._:-]{1,96}$'),
    value       JSONB NOT NULL CHECK (jsonb_typeof(value) = 'object'),
    version     BIGINT NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_by  TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- keys: routing:<task>  model:<model_key>  budget:<task>  monitor:global  monitor:model:<model_key>

CREATE TABLE public.ai_settings_audit (
    id          BIGSERIAL PRIMARY KEY,
    key         TEXT NOT NULL,
    old_value   JSONB, new_value JSONB,            -- NULL new_value = deleted (override cleared)
    old_version BIGINT, new_version BIGINT,
    actor       TEXT NOT NULL,
    reason      TEXT CHECK (reason IS NULL OR length(reason) <= 200),
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON public.ai_settings_audit (key, at DESC);
```

Functions:

* `ai_setting_put(p_key, p_value, p_expected_version, p_actor, p_reason)` → `(o_version)`: inserts when `p_expected_version`
  is 0 and the key is absent, else updates only when `version = p_expected_version` (compare-and-swap; a stale writer gets no
  row and the API answers 409). Writes the audit row **in the same transaction**.
* `ai_setting_delete(p_key, p_expected_version, p_actor, p_reason)`: clears an override (routing back to default), audited.
* `ai_settings_list(p_prefix)` → `(key, value, version, updated_at, updated_by)`.
* `ai_settings_version()` → `max(updated_at)` + row count: a cheap change detector for caches.

One table rather than four: the four kinds are all small, rarely written, versioned and audited the same way; separate tables
would duplicate the CAS and audit code four times. Validation of the value shape stays where it is today (Pydantic bodies and
`router.validate_chain`), and the key pattern stops arbitrary keys. Secrets cannot be written: no API path accepts a key
value, and the function rejects values containing `nvapi-`, `sk-`, `Bearer ` or `eyJ` prefixes (defence in depth).

### 5.2 Usage events (S7, S8)

```sql
CREATE TABLE public.ai_usage_events (
    id            UUID PRIMARY KEY,                -- generated by the API per event: idempotency key
    ts            TIMESTAMPTZ NOT NULL,
    day           DATE GENERATED ALWAYS AS ((ts AT TIME ZONE 'UTC')::date) STORED,
    scope         TEXT NOT NULL CHECK (scope IN ('app', 'monitor')),
    task          TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, served_model TEXT,
    success       BOOLEAN NOT NULL, fallback BOOLEAN NOT NULL DEFAULT false,
    attempt       SMALLINT NOT NULL DEFAULT 0, retries SMALLINT NOT NULL DEFAULT 0,
    latency_ms    INTEGER NOT NULL CHECK (latency_ms >= 0),
    http_status   SMALLINT, error_code TEXT,
    prompt_tokens INTEGER, completion_tokens INTEGER, total_tokens INTEGER,         -- provider-reported only
    est_total_tokens INTEGER, tokens_estimated BOOLEAN NOT NULL DEFAULT false,     -- never mixed with reported
    charged_tokens INTEGER NOT NULL DEFAULT 0 CHECK (charged_tokens >= 0),        -- what the budget was charged
    reservation_id UUID,                                                           -- link to the ledger (5.3)
    request_id    TEXT, job_id TEXT, user_id TEXT, admin_id TEXT
);
CREATE INDEX ON public.ai_usage_events (day, scope, task);
CREATE INDEX ON public.ai_usage_events (ts DESC);
CREATE INDEX ON public.ai_usage_events (user_id) WHERE user_id IS NOT NULL;
```

* `ai_usage_record(p_event JSONB)`: `INSERT ... ON CONFLICT (id) DO NOTHING` (a retried write is counted once).
* `ai_usage_summary(p_from DATE, p_to DATE, p_scope TEXT)`: the aggregates `usage.aggregate` builds in Python today, done in
  SQL over the index (no 8,000-event window).
* `ai_usage_forget_user(p_user_id)`: account deletion (replaces `forget_user_usage`).
* `ai_usage_prune(p_app_days, p_monitor_days)`: retention (90 and 7 by default).

Volume check: a Supabase Free project has 500 MB of database storage and pauses after a week of low activity
([Supabase knowledge base](https://supabase.com/kb/faqs/platform/database-only-cost); content rephrased). At
the monitor defaults (about 7 models every 60 s) raw monitor events would be about 10,000 rows a day, roughly 2-3 MB a day,
15-20 MB for 7 days. That fits, but it is the largest new consumer. Option kept open: write monitor usage as daily per-model
counters only (`ai_budget_days` already holds the token totals) and keep raw rows only for failures.

### 5.3 Budget ledger (S6) with atomic reservations

```sql
CREATE TABLE public.ai_budget_days (
    day       DATE NOT NULL,
    task      TEXT NOT NULL,
    reserved  BIGINT NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    consumed  BIGINT NOT NULL DEFAULT 0 CHECK (consumed >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (day, task)
);

CREATE TABLE public.ai_budget_reservations (
    id          UUID PRIMARY KEY,                      -- one per provider attempt; idempotency key
    day         DATE NOT NULL, task TEXT NOT NULL,
    tokens      BIGINT NOT NULL CHECK (tokens > 0),    -- reserved upper bound
    status      TEXT NOT NULL CHECK (status IN ('RESERVED', 'SETTLED', 'RELEASED', 'EXPIRED')),
    actual      BIGINT CHECK (actual IS NULL OR actual >= 0),
    estimated   BOOLEAN,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    settled_at  TIMESTAMPTZ,
    request_id  TEXT,
    FOREIGN KEY (day, task) REFERENCES public.ai_budget_days (day, task)
);
CREATE INDEX ON public.ai_budget_reservations (expires_at) WHERE status = 'RESERVED';
```

Daily reset without deleting history: a new UTC day is a new `(day, task)` row. Old rows stay and are the daily history.

Functions (algorithm in section 6.1): `ai_budget_reserve`, `ai_budget_settle`, `ai_budget_release`,
`ai_budget_expire`, `ai_budget_status(p_day)`.

### 5.4 Model runtime status and circuit breaker (S3, S9)

```sql
CREATE TABLE public.ai_model_runtime (
    model_key       TEXT PRIMARY KEY,
    status          TEXT NOT NULL, last_success TIMESTAMPTZ, last_failure TIMESTAMPTZ,
    last_error      TEXT CHECK (last_error IS NULL OR length(last_error) <= 200),
    failure_count   INTEGER NOT NULL DEFAULT 0, last_latency_ms INTEGER,
    -- circuit breaker
    cb_failures     INTEGER NOT NULL DEFAULT 0,
    cb_opened_at    TIMESTAMPTZ, cb_opened_count INTEGER NOT NULL DEFAULT 0,
    cb_probe_holder TEXT, cb_probe_started TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

* `ai_model_record(p_model, p_success, p_latency, p_error, p_counts_toward_circuit, p_threshold)`: one atomic `UPDATE`
  (row lock) that does what `_update_status` and `record_success/record_failure` do now.
* `ai_circuit_try_probe(p_model, p_holder, p_cooldown_s)`: claims the half-open slot with
  `UPDATE ... WHERE cb_opened_at <= now() - cooldown AND (cb_probe_started IS NULL OR cb_probe_started < now() - cooldown)
  RETURNING`; exactly one instance wins; a stale claim expires after one cooldown (same rule as the in-memory fix).

Persistence and expiry rules: an open circuit is honoured until `cb_opened_at + cooldown`; after that it is half-open; state
older than one hour without updates is treated as closed (`ai_circuit_view` applies this, so a forgotten row never blocks a
model). Reads are cached per process for 5 s, so the breaker adds no database round trip per request.

### 5.5 Monitor (S10 in `ai_settings`; S11, S12, S13)

```sql
CREATE TABLE public.ai_monitor_state (
    model_key   TEXT PRIMARY KEY, record JSONB NOT NULL, next_due_at TIMESTAMPTZ,
    version     BIGINT NOT NULL DEFAULT 1, updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE public.ai_monitor_history (
    id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ NOT NULL, model_key TEXT NOT NULL, provider TEXT NOT NULL,
    status TEXT, ok BOOLEAN, latency_ms INTEGER, http_status SMALLINT, error_category TEXT,
    error TEXT CHECK (error IS NULL OR length(error) <= 160), consecutive_failures INTEGER,
    method TEXT NOT NULL, tokens_total INTEGER NOT NULL DEFAULT 0, tokens_estimated BOOLEAN, source TEXT NOT NULL,
    skipped TEXT
);
CREATE INDEX ON public.ai_monitor_history (model_key, ts DESC);
CREATE TABLE public.ai_leases (
    name TEXT PRIMARY KEY, holder TEXT NOT NULL, expires_at TIMESTAMPTZ NOT NULL, renewed_at TIMESTAMPTZ NOT NULL
);
```

* `ai_monitor_save(p_model, p_record, p_next_due, p_expected_version)`: CAS update.
* `ai_monitor_history_add(p_row)`; `ai_monitor_prune(p_days, p_keep_per_model)` (window function delete).
* `ai_lease_acquire(p_name, p_holder, p_ttl_s)` / `ai_lease_renew` / `ai_lease_release`: the scheduler runs only while it holds
  `monitor-scheduler`. This replaces the file lock and is a real cross-instance lock with explicit expiry (an instance that dies
  loses the lease after the TTL, 60 s proposed). `ai/deployment.py` keeps its checks for the topology it cannot know about
  (scale to zero still stops the loop, and the lease then simply expires).


---

## 6. Transaction and concurrency design

* One operation = one `rpc()` = one transaction. Row locks only (`SELECT ... FOR UPDATE` on a single `ai_budget_days` row);
  settings use version compare-and-swap; runtime updates are single-statement `UPDATE`s, so unrelated tasks and models never wait
  for each other.
* Caller-generated ids (reservation id, usage event id) make every retried RPC idempotent.
* The UTC day comes from the database clock inside the function, never from the instance.
* Settings are cached per process for 5 s and invalidated on a local admin write; budget decisions never use a cache.

### 6.1 Atomic budget reservation

Unit of reservation: **one provider attempt** (each same-model retry and each fallback attempt is separate, because each can
consume tokens).

**Reserve** `ai_budget_reserve(p_id UUID, p_task TEXT, p_tokens BIGINT, p_limit BIGINT, p_ttl_s INT)`:

1. If a reservation `p_id` exists, return it unchanged (idempotent retry).
2. `INSERT INTO ai_budget_days (day, task) VALUES (today, p_task) ON CONFLICT DO NOTHING`, then lock the row
   `SELECT reserved, consumed ... FOR UPDATE`.
3. Expire this row's overdue reservations first (same rule as **Expire**, below), inside the lock.
4. If `p_limit IS NOT NULL AND consumed + reserved + p_tokens > p_limit`: return `refused` with the remaining allowance. Nothing
   is written. The gateway raises `BudgetExceeded` without calling the provider, as now.
5. Else insert the reservation (`RESERVED`, `expires_at = now() + p_ttl_s`) and `reserved += p_tokens`; return `granted`.

The limit is resolved by the API from `ai_settings` (`budget:<task>`), then the environment, then the monitor default, exactly
as `budget.limit_for` does now, and passed in. Concurrent callers serialise on the row lock, so the sum of granted reservations
can never exceed the limit. **This closes F3.**

**Reservation size** (`p_tokens`): an upper bound for the attempt = estimated prompt tokens (characters / 4, the gateway's
existing estimator) + the request's `max_tokens` after the model's `min_output_tokens` floor. Example: Inkling 2 Mini with a
6,000-token floor reserves about 6,500 for a vocabulary batch even though it typically uses 2,000-4,500 (Phase 2 data); the
unused part is released at settlement. Reservations are therefore conservative but never permanent.

**Settle** `ai_budget_settle(p_id, p_actual, p_estimated)` after the call returns or fails:

1. Lock the reservation row; lock its day row.
2. `RESERVED` → `reserved -= tokens; consumed += actual; status = SETTLED`.
3. `SETTLED` or `RELEASED` → no change (idempotent).
4. `EXPIRED` (the sweep already charged the full reservation): `consumed += actual - tokens` (correct the conservative charge;
   never below zero) and mark `SETTLED`.
5. The usage event is written in the same transaction (`charged_tokens = actual`, `reservation_id = p_id`), so "counted" and
   "logged" cannot diverge.

**Release** `ai_budget_release(p_id)`: a call refused before inference (429, 401/403, 400, connection refused) consumed
nothing; `reserved -= tokens`, `status = RELEASED`.

**Expire** `ai_budget_expire()`: for `RESERVED` rows past `expires_at` (a process died mid-call): `reserved -= tokens; consumed
+= tokens; status = EXPIRED`. The full reservation is charged because the provider may have processed the request; a late
settlement corrects it (step 4). Run inside every reserve (step 3) and from the existing recovery loop every 60 s. TTL = the
model's timeout + 60 s.

**Actual tokens** (policy for missing usage):

| Provider answer | `p_actual` | `estimated` |
|---|---|---|
| success with a usage object | reported `total_tokens` | false |
| success without usage | prompt estimate + output characters / 4 | true |
| failure after inference (timeout, cut off, malformed) with usage | reported total | false |
| failure after inference without usage | the full reservation (conservative) | true |
| refused before inference (429, auth, bad request, connect error) | release | n/a |

This keeps today's distinction (`call_usage(prompt_processed=...)`) and never adds estimated to reported numbers in reports:
`ai_usage_events` stores both columns separately, and `charged_tokens` records what the budget used.

**Generation jobs.** The per-job `token_budget` in the job record (durable since 027) stays as is; the task budget is enforced
per attempt by the ledger. A job stopped by `token_budget_exhausted` resumes the next UTC day or with a higher limit, as today.

---


---

## 7. Migration and backfill plan

1. **Migration 029** (additive: tables, indexes, functions, grants; no seed rows). Rehearsed in CI on PostgreSQL, then applied
   through a guarded `m029` stage modelled on `m027` (pinned SHA-256, project fingerprint from `ai-audit`, one transaction, object
   and grant checks, a functional check inside a rolled-back transaction, a drift check of every other table).
2. **Capture before the release** (owner, read-only endpoints): `GET /api/admin/ai/routing` (`is_override`), `/ai/models`
   (enabled), `/ai/budgets` (`source`, `used_today`), `/ai/monitor` (settings). There is nothing to import in place, because the
   deploy that ships the new code wipes `/tmp`.
3. **Deploy** the release (owner decision). With migration 029 present the backend uses the database; without it, AI calls are
   refused with `ai_state_unavailable` and `/readyz` reports it (no file fallback).
4. **Re-apply** the captured settings through the admin API (each change audited); optionally post an audited opening balance
   per task equal to the captured `used_today` so the release day does not get a second allowance.
5. Optional `POST /api/admin/ai/state/import-legacy` (dry run by default, insert-only, never over an existing row) for hosts
   where a `config.json` survives (local development).

Precedence: database row > environment variable > code default. A file value never overwrites a database row. A setting key
`AI_STATE_BACKEND` selects `database` (default when `DB_BACKEND=supabase`) or `file` (refused at startup when `RENDER` or
`K_SERVICE` is set).

---

## 8. Failure and recovery scenarios

| Scenario | Behaviour |
|---|---|
| Deploy or restart | the new process reads the same rows; counters, settings, breaker and monitor state continue; the scheduler takes the lease after the old holder's TTL (60 s) |
| PostgreSQL unreachable at startup | AI calls refused (`ai_state_unavailable`), `/readyz` false for `ai_state`, admin AI endpoints 503; no file state is created |
| PostgreSQL unreachable at runtime | reservation fails → call refused (fail closed); settings served from a last-known-good cache for at most 10 minutes with `stale: true`; breaker falls back to process memory (`shared: false`); scheduler pauses; manual checks 503 |
| Migration 029 missing | same as an outage at startup, with an error naming the migration |
| Malformed setting row | rejected by CHECK constraints at write time; an unexpected shape at read time is logged and that one setting falls back to the code default **without writing anything back** |
| Process dies after reserving | the reservation expires and is charged in full; a late settlement corrects it |
| Provider succeeded, settle failed | same as above; the usage event is written by the late settlement (idempotent id) |
| Two admins edit the same route | one succeeds, the other gets 409 and re-reads; both visible in the audit |
| Several instances | exact budgets; settings converge within 5 s; one scheduler |
| UTC midnight during a call | charged to the reservation's day |

Supabase is also the learner database, so an outage already takes the application down; these rules make the AI parts fail
visibly instead of resetting.

---

## 9. Security and access controls


* RLS enabled on every new table, **no policies**; `REVOKE ALL` from `PUBLIC`, `anon`, `authenticated`.
* Functions `SECURITY DEFINER`, owned by `postgres`, `SET search_path = public, pg_temp`, `EXECUTE` granted to `service_role`
  only. `service_role` gets `SELECT` on the tables (admin reads) and **no** `INSERT`/`UPDATE`/`DELETE`: the functions are the
  only write path. This is stricter than 027 (finding L-1, where `service_role` can still `UPDATE` jobs directly).
* No provider keys or secrets in any table (section 5.1 check). `last_error` and monitor `error` are length-limited and are
  sanitised by the application before the call, as today (`_redact`).
* `user_id` in usage events is personal data: indexed for deletion (`ai_usage_forget_user`) and pruned at 90 days.

---

* Admin routes keep `get_current_admin`; the new audit read (`GET /api/admin/ai/settings/audit`) is admin-only and returns
  actor ids, keys and values, never request content or secrets.
* Existing RLS and service-role protections are not weakened; the new tables follow migration 019's baseline.

---

## 10. Test plan

| # | Test | Where |
|---|---|---|
| T1 | Settings, toggles, budgets and monitor settings survive a new process with an empty `/tmp` (inverts F1) | local PostgreSQL (CI) |
| T2 | Counters survive a restart; the next UTC day starts a new row; past days kept (inverts F2) | local PostgreSQL |
| T3 | 50 concurrent reservations for the last tokens: granted sum ≤ limit, refused count exact (inverts F3) | local PostgreSQL, threads and two connections |
| T4 | Reservation expiry charges in full; late settle corrects; double settle is a no-op | local PostgreSQL |
| T5 | Timeout, retry, partial success: one reservation per attempt; refused-before-inference released; reported vs estimated kept apart | local PostgreSQL + fake provider |
| T6 | Monitor usage only in `scope=monitor`; Model Insights and usage statistics unaffected (keeps PR #5) | local PostgreSQL |
| T7 | Monitor budget exhaustion pauses probes without a provider call or status change | local PostgreSQL |
| T8 | Database outage: calls refused, no file written, recovery resumes counts | unit (fake repository) |
| T9 | Startup with migration 029 missing; malformed rows; no write-back of defaults (inverts F4) | unit + local PostgreSQL |
| T10 | Legacy import: insert-only, never over a row, dry run by default | local PostgreSQL |
| T11 | Duplicate usage ids and reservation ids counted once | local PostgreSQL |
| T12 | `anon`/`authenticated` cannot select or execute; `service_role` cannot write tables directly; admin routes 401/403; secret-shaped values refused | local PostgreSQL + API tests |
| T13 | Breaker shared across connections; exactly one half-open probe; state older than one hour ignored (inverts F7) | local PostgreSQL |
| T14 | Two monitor instances: only the lease holder probes; the lease expires after a crash | local PostgreSQL |
| T15 | Migration 029 idempotent; rollback keeps rows and refuses twice; re-apply restores | local PostgreSQL |
| T16 | Retention: usage 90 / 7 days; history 7 days and 1,000 per model | local PostgreSQL |
| P1 | After applying 029 in production: guarded stage checks objects, grants and a rolled-back functional check, 0 rows left, no drift | **controlled production** (protected workflow, owner approval) |
| P2 | After deploying: `/readyz` reports `ai_state: true`; `GET /ai/budgets` shows database-backed counters; one setting survives a restart | **controlled production** (owner) |

The characterization tests in `backend/tests/test_h1_state_characterization.py` (F1-F7) are replaced by T1-T13 when the design
is implemented.

---

## 11. Rollback strategy

* **Code**: redeploy the previous release; it uses `/tmp` files again (empty) and ignores the new tables.
* **Schema**: `029_ai_operational_state_rollback.sql` drops the functions and renames the tables to `*_rolled_back_029`, keeping
  every row; it refuses to run twice (the 027 pattern). Re-applying 029 and renaming back restores them.
* **Data**: counters are corrected by audited adjustments through the ledger functions, never by editing rows by hand. There is no
  Supabase backup or PITR on the current plan (owner decision), so 029 must stay additive.

---

## 12. Phased implementation plan

| Phase | Scope | Files and functions | Production change |
|---|---|---|---|
| 1 | Migration 029, rollback, verification script, PostgreSQL tests (T1-T4 and T11-T16 at SQL level); guarded `m029` stage | `backend/migrations/proposed/029_ai_operational_state.sql`, `..._rollback.sql`, `backend/migrations/verify/029_functional_check.sql`, `backend/tools/prod_migrate.py` (`stage_m029`), `.github/workflows/prod-db-migrations.yml`, `backend/tests/test_pg_ai_operational_state.py` | migration only, owner-approved |
| 2 | Store interface and adapter | new `backend/ai/state_backend.py`; `backend/db/supabase_repo.py` (`ai_setting_*`, `ai_budget_*`, `ai_usage_*`, `ai_model_*`, `ai_monitor_*`, `ai_lease_*`); `backend/ai/state_store.py` delegates; `server.py` startup probe; `/readyz` field | deploy |
| 3 | Budget ledger | `backend/ai/budget.py` (`reserve`, `settle`, `release`; remove `_seed`/`add`), `backend/ai/gateway.py` (`_with_retry`, `run_chat`, `run_json`, `run_embedding`, `run_translation`, speech, rerank), `backend/ai/usage.py` (`record` → settle), `backend/ai/monitor.py` (`check_model`), `backend/ai/jobs.py` (recovery loop calls `ai_budget_expire`) | deploy |
| 4 | Settings with compare-and-swap and audit | `state_store.set_routing`, `set_budget`, `update_model_state` (admin part), `set_monitor_settings`; `router.configured_chain`; `registry.is_enabled`; `admin_routes.py` (409, audit endpoint); admin web `apps/admin-web/app/(admin)/ai/page.tsx`, mobile `frontend/app/admin/routing.tsx` (version, updated_by) | deploy |
| 5 | Runtime state, breaker, monitor, lease | `gateway._update_status` → `ai_model_record`; `health.CircuitBreaker` (shared backend + 5 s cache); `monitor.Monitor.check_model`, `tick`, `start` (lease), history; `deployment.py` | deploy |
| 6 | Reporting in SQL; retire files | `usage.aggregate` → `ai_usage_summary`; `insights.model_insights`; `state_store.forget_user_usage`; `embedding_jobs.py` file fallback; docs | deploy |

Risks: two extra RPCs per provider attempt (Render-to-Supabase latency **UNVERIFIED**, measure in phase 2); AI features stop during
a database outage (intended); conservative reservations for reasoning models can refuse a call near the limit; database growth on
the Free plan (section 5.2; monitor events are the main consumer).

---

## 13. Acceptance criteria

1. A deploy or restart does not change any setting, counter, breaker or monitor state (T1, T2, T13, T14, P2).
2. Saved routing and model toggles are never replaced by code defaults while a row exists; a missing or malformed row never causes
   a write-back (T1, T9).
3. Under 50 concurrent calls the consumed + reserved total never exceeds the limit (T3).
4. Every provider attempt has exactly one reservation and at most one settlement; failed, retried and partial calls follow the
   table in section 6.1 (T4, T5, T11).
5. Monitor usage is recorded only with `scope=monitor`, has its own budget, and never appears in application statistics or
   Model Insights (T6, T7).
6. With the database unavailable no AI call is made and no file state is created (T8).
7. No secret or provider key can be stored; client roles have no access; service_role cannot write tables directly (T12).
8. Every admin setting change produces exactly one audit row (T1, T12).
9. Migration 029 is idempotent and reversible without data loss (T15, P1).
10. All existing admin API contracts and authorization tests pass unchanged.

Unresolved questions and limitations: the Render-to-Supabase round-trip time; whether a Cloud Run service exists; the release-day
opening balance needs owner-captured numbers; the Free plan's 500 MB limit and one-week inactivity pause apply to the new tables
too; auth rate limiters remain per process (separate follow-up).


---

## 14. Implementation decisions (final)

| Topic | Decision | Where |
|---|---|---|
| Budget limit consistency | The effective limit is resolved **inside** `ai_budget_reserve`, in the transaction that holds the `(day, task)` row lock: a saved admin budget row (`ai_settings 'budget:<task>'`) always wins; the caller only passes the environment or built-in fallback, which cannot change without a restart. A stale application cache therefore cannot apply an old admin limit. Every reservation stores `limit_tokens`, `limit_source` and `limit_version` for audit. | `029_ai_operational_state.sql`, `ai/budget.reserve`, test `test_lowering_the_admin_budget_applies_to_every_later_reservation` |
| Reservation idempotency | An identical retry of a reservation id returns the stored reservation, and is granted only while it is still open (`RESERVED`, not expired): a finished or expired id never authorises another provider call (the Python layer raises `StateConflict`). A reuse with a different task, token amount, request id or (when given) day raises `VS409`. | `ai_budget_reserve`, `test_reservation_idempotency_and_conflicting_reuse`, `test_a_replayed_reservation_id_is_granted_only_while_it_is_open` |
| Uncertain outcomes | Timeouts, connection errors and 5xx are `uncertain`: the full reservation is charged and never released; abandoned reservations expire (charged in full) in `ai_budget_reserve` and in the recovery loop (`ai_budget_expire`, safe on every instance at once); a later `settle` with **provider-reported** usage reconciles an UNCERTAIN or EXPIRED reservation exactly once, on the reservation's own UTC day. An estimate never lowers a full charge. Released only when refused before inference (429, auth, configuration, 4xx, 404/410). | `ai/budget.decide`, `ai_budget_finalize`, `test_an_estimate_never_lowers_an_expired_or_uncertain_charge_and_the_event_is_kept_once` |
| Usage + settlement atomicity | The usage event is inserted by `ai_budget_finalize` in the same transaction; event ids are UUIDs generated per attempt (`ON CONFLICT DO NOTHING`). A finalize that finds the reservation already finished (expired by recovery) still stores the attempt's first event, with the charge that stands. A failed finalize RPC is retried three times with the same ids; if it still fails the reservation expires and is charged in full. Settled tokens are clamped to the ledger's per-attempt bound (100,000,000). | `ai/usage.record`, `ai/budget.finalize` |
| Speech | Speech synthesis reports no token usage; a successful synthesis is settled at its input estimate (`len(text)/4 + 1`, flagged estimated), so a speech budget is enforceable (it used to settle 0). | `gateway.run_speech` |
| Scope | Derived in SQL from the task (`model_health_check` → `monitor`), never taken from the caller. The admin "ping" is accounted as a monitor probe. | `ai__usage_insert`, `gateway.ping` |
| Audit actor | The admin routes pass `admin_actor(admin)`: the authenticated session's user id, sanitised. No request body field is read; client roles cannot execute the functions at all. | `admin_routes.admin_actor`, `test_admin_api_audits_the_session_admin_not_the_body` |
| Function security | 26 API functions `SECURITY DEFINER` with `SET search_path = public, pg_temp`, `REVOKE ALL FROM PUBLIC/anon/authenticated`, `GRANT EXECUTE TO service_role`; 6 internal helpers owner-only; no dynamic SQL in any function (only the migration's own grant block uses `format(%I)` over fixed names); every input validated (invalid input raises SQLSTATE `22023`, conflicts `VS409`). Tables: RLS on, no policies, `service_role` SELECT only; identity sequences revoked. | migration 029, `test_schema_rls_and_least_privilege`, `prod_migrate.verify_m029_objects` |
| Credentials | Settings values, create/update/delete reasons, usage events, monitor state and history rows and model errors that look like keys, bearer tokens, JWTs or connection URLs are refused by the database. Provider error text is redacted in Python with the same pattern before the breaker write, so a provider that echoes a key can neither store it nor make the write fail (which used to abort the request's fallback chain). | `ai__looks_secret`, `state_backend.redact`, `health.record_async` |
| Settings shape | Unexpected value shapes are skipped at read time (code default applies) and logged; nothing is written back. Local mode now refuses to build on an unreadable `config.json` (it used to erase it). | `state_store._cfg_from_rows`, `_read_json_strict` |
| Caches | Settings 5 s (invalidated on a local write), last good copy for at most 10 minutes during an outage (`_stale: true`); breaker view 5 s; budget decisions never cached. | `state_store.load_config`, `health._rows` |
| Breaker | Decision logic unchanged; in database mode the state is `ai_model_runtime`, updated atomically with the runtime status in one `ai_model_record` call per attempt; the half-open slot is claimed with `ai_circuit_try_probe` (one winner across instances; a stale claim expires after one cool-down); rows without updates for an hour count as closed. | `ai/health.*_async` |
| Scheduler | Database mode: a `monitor-scheduler` lease (60 s TTL, renewed every 5 s tick) replaces the file lock; `ai/deployment.py` topology rules still apply. The scheduler is not enabled by this change. | `monitor._hold_lease` |
| Reporting | `GET /ai/usage` is aggregated in SQL (`ai_usage_summary`, 90-day window, no event cap); Model Insights reads application events from PostgreSQL (`ai_usage_recent`, scope `app`). | `ai/usage.aggregate`, `ai/insights.py` |
| Retention | Application usage 90 days, probe usage 7 days, monitor history 7 days and 1,000 per model; finished reservations and day rows older than 90 days. Run hourly by the recovery loop on every instance (idempotent). | `ai_usage_prune`, `ai_monitor_prune`, `ai/jobs._background_loop` |
| Files | Production never touches `config.json`, `usage*.jsonl`, `monitor_state.json`, `health.jsonl` or `monitor.lock`; `AI_STATE_BACKEND=file` is refused on Render/Cloud Run; the embedding-job file fallback runs only in local mode. | `ai/state_backend.configure`, `ai/embedding_jobs.py` |
| Readiness | `/readyz` reports `checks.ai_state` and `checks.ai_state_mode` without gating readiness (non-AI features keep serving while AI is paused). | `server.readyz` |
| Settings import | `POST /api/admin/ai/state/import-legacy` with `{"dry_run", "config"}`: `config` is the capture of the running pre-H-1 API in the config.json shape, produced offline by `tools/ai_settings_capture.py` (only values that differ from code defaults). Dry run unless `dry_run` is exactly `false`; insert-only (expected version 0), so a repeated or partially failed import is safe; every value validated with the admin write routes' rules; a per-key report (`would_import`, `imported`, `already_saved`, `already_saved_differs` with both values, `invalid` with the reason). An unreadable local `config.json` is an error, never "empty". Usage is not imported. | `state_store.import_legacy_settings`, `admin_routes.validate_import_setting`, runbook sections 2, 3, 7, 8 |
| Opening balance | Not offered as a direct write (counters change only through reservations); the runbook lowers the release-day budget to `limit - used_today` for the rest of that UTC day, or releases just after 00:00 UTC. | runbook section 8 |
| Monitor state writes | Each check saves only its own model's record (`save_monitor_records`, one upsert per model), so a scheduler on one instance and a manual check on another never overwrite each other's models with an older snapshot. | `ai/monitor.py`, `test_two_instances_checking_different_models_never_lose_each_others_record` |
| Rollback and re-apply | The rollback renames each table's indexes and identity sequences with it (`*_rb029`); without that, a re-apply found the old index names taken and created no secondary index on the new tables. `verify_m029_objects` checks every index, one definition per function, no PUBLIC execute, function ownership and closed identity sequences. | rollback SQL, `prod_migrate.M029_INDEXES`, `test_zz_rollback_...` |
| Behaviour change | Budgets are now hard limits per attempt: an attempt whose maximum (prompt estimate + `max_tokens`, at least the model's output floor) does not fit is refused even if its actual use would have fitted. Admin budgets below one request's maximum refuse every call. | `ai/budget.py` |

Measured (CI, local PostgreSQL 16, psycopg, not production): `reserve + finalize` = **1.9-2.7 ms** per provider attempt; 50
concurrent reservations in **109-191 ms**. These numbers describe the CI runner only and are not an estimate of production.
Production adds two HTTPS round trips from Render to Supabase per attempt; that latency is **UNVERIFIED** (no production
access from the build environment). The runbook (section 11) measures it with read-only admin GETs and the server-side
`state_backend.rpc_avg_ms`, without any AI generation.

Database round trips per provider attempt: `ai_budget_reserve` and `ai_budget_finalize` (which also stores the usage event)
always; `ai_model_record` once per model tried (not per same-model retry); `ai_circuit_try_probe` only for a half-open
circuit. Settings and the breaker view are read at most every 5 s per instance. Storage: application usage events about 0.5-1 KB each;
monitor probes (if the scheduler is enabled at the defaults) about 10,000 rows a day, 15-20 MB for the 7-day window, the main
consumer of the Free plan's 500 MB.
