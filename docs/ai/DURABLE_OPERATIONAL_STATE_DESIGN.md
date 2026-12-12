# Durable AI operational state in PostgreSQL (H-1): design

Status: **design only.** Nothing here is implemented, migrated or deployed. The proposed migration is numbered **029**
(025 and 026 are taken by proposed files, 027 is applied, 028 is the word-key repair table that was found not to be needed).

Evidence labels: **CODE** (read in the repository at `main` `f78be94` plus PR #5), **WORKFLOW/DB** (protected production
audit), **UNVERIFIED** (not observable with the access available).

---

## 1. Current architecture and failure analysis

All AI operational state outside generation jobs lives in `backend/ai/state_store.py`, a module that reads and writes JSON
files in one directory, plus process memory in several modules.

* The directory is `VOCABIST_AI_STATE_DIR`, set to `/tmp/vocabist-ai-state` by `backend/Dockerfile` (line 34). **CODE**
* `render.yaml` declares no persistent disk, and `docs/RENDER.md` records that this state "resets on every deploy or restart".
  **CODE**. The live Render service settings are **UNVERIFIED**.
* The container runs one uvicorn process (`Dockerfile` `CMD`, no `--workers`). **CODE**
* File writes are atomic replaces (`_write_json`), serialised by one `asyncio.Lock` per process. There is no cross-process or
  cross-instance coordination except the monitor's `fcntl` lock, which only covers processes sharing one disk. **CODE**

Failure modes, in order of impact:

| # | Failure | Mechanism (CODE) | Consequence |
|---|---|---|---|
| F1 | Daily token budgets reset | `ai/budget._seed` rebuilds today's counters from `usage.jsonl` (and, with PR #5, `usage_monitor.jsonl`); both are in `/tmp` | After every deploy or restart a task can spend its whole daily budget again |
| F2 | Budgets overshoot under concurrency | `budget.check` reads the counter, the call runs, `budget.add` adds afterwards | Every request in flight when the limit is reached completes; overshoot = sum of in-flight calls |
| F3 | Budgets fail open | `_seed` swallows read errors ("an unreadable log must not block AI calls"); `append_usage` swallows write errors | A broken log means no enforcement and no accounting, silently |
| F4 | Admin budgets revert | `set_budget` writes `config.json` | A deploy removes admin limits; the task falls back to `AI_TOKEN_BUDGET_<TASK>` or no limit |
| F5 | Routing overrides revert | `set_routing` writes `config.json` | Routing silently returns to `DEFAULT_ROUTING`; production overrides are **UNVERIFIED** today |
| F6 | Model enable/disable reverts | `update_model_state(key, {"enabled": ...})` writes `config.json` | A disabled model becomes routable again after a deploy |
| F7 | Admin config and runtime status share one file | `gateway._update_status` rewrites `config.json` after **every** provider call (status, latency, failure count) | Hot rewrites of the file holding admin settings; a read-modify-write race with an admin change in the same process is serialised only by the in-process lock |
| F8 | Circuit breaker forgets | `ai/health.CircuitBreaker` is a dict in memory | A restart retries a dead endpoint; with several instances each learns separately |
| F9 | Monitor state and history lost | `monitor_state.json`, `health.jsonl`, `usage_monitor.jsonl`, `config.json["monitor"]` in `/tmp` | Statuses return to UNKNOWN, settings to defaults, history is empty after a deploy |
| F10 | Multi-instance divergence | All of the above per instance | Different budgets, routing and breaker views per instance; `ai/deployment.py` refuses only the scheduler, not the API |
| F11 | No audit trail for AI settings | Changes are logged to stdout (`vocabist.admin` logger) only | Who changed routing or budgets cannot be reconstructed after the log is gone |

Migration 027 makes **only generation jobs** durable. **WORKFLOW/DB** (run 48749705200).

---

## 2. State inventory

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
| S18 | Embedding jobs | Supabase `embedding_jobs` table, file fallback (`embedding_jobs.py` lines 59-62, 83-86) | `create_embedding_job` | admin API | durable when the database write works | already durable | low | forever | admin data | yes; review the file fallback (section 6.4) |
| S19 | Login and password-reset rate limiters | memory `password_reset.SlidingWindowLimiter` | auth routes | auth routes | lost | Out of scope for H-1 (security control; per instance) | | 15-60 min | security | noted as follow-up |

Hidden state found during the investigation: **S3** (runtime status inside the admin config file, rewritten on every call),
**S18** (embedding jobs' file fallback), **S19** (auth rate limits, separate from AI).

---

## 3. Proposed PostgreSQL schema (migration 029)

Principles: few tables with clear ownership; every write through `ai_*` functions; append-only where possible; one row per
counter key so updates can lock a single row; JSONB only for settings values whose shape the API already validates.

### 3.1 Settings and audit (S1, S2, S4, S10)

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

### 3.2 Usage events (S7, S8)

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
    reservation_id UUID,                                                           -- link to the ledger (3.3)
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

### 3.3 Budget ledger (S6) with atomic reservations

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

Functions (section 5 has the algorithm): `ai_budget_reserve`, `ai_budget_settle`, `ai_budget_release`,
`ai_budget_expire`, `ai_budget_status(p_day)`.

### 3.4 Model runtime status and circuit breaker (S3, S9)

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

### 3.5 Monitor (S10 in `ai_settings`; S11, S12, S13)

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

### 3.6 Security and RLS

* RLS enabled on every new table, **no policies**; `REVOKE ALL` from `PUBLIC`, `anon`, `authenticated`.
* Functions `SECURITY DEFINER`, owned by `postgres`, `SET search_path = public, pg_temp`, `EXECUTE` granted to `service_role`
  only. `service_role` gets `SELECT` on the tables (admin reads) and **no** `INSERT`/`UPDATE`/`DELETE`: the functions are the
  only write path. This is stricter than 027 (finding L-1, where `service_role` can still `UPDATE` jobs directly).
* No provider keys or secrets in any table (section 3.1 check). `last_error` and monitor `error` are length-limited and are
  sanitised by the application before the call, as today (`_redact`).
* `user_id` in usage events is personal data: indexed for deletion (`ai_usage_forget_user`) and pruned at 90 days.

---

## 4. Transaction and concurrency design

* **Access path.** The API talks to Supabase through `supabase-py` (PostgREST over HTTPS). Each function call is one HTTP
  request and one database transaction. Session-level features (advisory locks, `LISTEN`) are not available that way, which is
  why leadership uses the `ai_leases` table and caches use short TTLs. **CODE** (`db/supabase_repo.py`).
* **Row locks, not table locks.** Budget operations lock one `ai_budget_days` row (`SELECT ... FOR UPDATE`); settings use
  version compare-and-swap; model runtime updates are single-statement `UPDATE`s. Unrelated tasks and models never wait for
  each other.
* **Caching.** Settings are read through a per-process cache (TTL 5 s, invalidated immediately on a local admin write). Another
  instance sees an admin change within 5 s. Budget decisions never use the cache: they are made inside `ai_budget_reserve`.
* **Idempotency.** Every write that can be retried carries an id generated by the caller before the first attempt
  (reservation id, usage event id). Retrying the RPC after a timeout cannot double count.
* **UTC days.** The day is computed by PostgreSQL (`(now() AT TIME ZONE 'UTC')::date`) inside the reserve function, never by the
  instance clock. A reservation is charged to the day it was made on, even if it settles after midnight.

---

## 5. Atomic budget reservation algorithm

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
can never exceed the limit. **This closes F2.**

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

## 6. Migration and backward-compatibility plan

### 6.1 What exists to migrate

* The Render state directory is wiped by every deploy, and deploying the new code is itself a deploy. **There is nothing to
  carry across in place**: whatever the running instance has in `/tmp` is lost at the moment the new release starts.
* Therefore the migration is a **capture and re-apply**, done by the owner before the release, through read-only endpoints
  that exist today: `GET /api/admin/ai/routing` (`is_override`), `GET /api/admin/ai/models` (enabled flags),
  `GET /api/admin/ai/budgets` (`source`), `GET /api/admin/ai/monitor` (settings). After the release the same values are written
  again through the admin API, which records each change in `ai_settings_audit`.
* Usage history and monitor history from `/tmp` are not migrated: they cover only the time since the last deploy, and the
  budget for the release day is protected conservatively (6.3).

### 6.2 Seeding and precedence

* Migration 029 creates empty tables. It inserts **no** defaults: code defaults (`DEFAULT_ROUTING`, registry `enabled`,
  `MONITOR_DEFAULT_DAILY_TOKENS`) apply when no row exists, exactly as an absent file entry does today.
* Precedence: database row > environment > code default. A file value is **never** written over a database row; there is no
  automatic file import.
* An optional admin endpoint `POST /api/admin/ai/state/import-legacy` (dry run by default, insert-only with `expected_version = 0`)
  can import a `config.json` that still exists (local development, a non-Render host). On Render it finds nothing.

### 6.3 Release day

* Today's counters start at zero in the ledger. To avoid a second full daily allowance on the release day, the release runbook
  sets the release-day budget low or runs the release early in the UTC day; alternatively the owner records today's consumption
  from `GET /api/admin/ai/budgets` before the deploy and the deploy runbook calls `ai_budget_reserve`/`settle` once per task with
  that amount as an "opening balance" (audited, `request_id = 'opening-balance'`).

### 6.4 Selection, outage behaviour and the end of the file store

* New setting `AI_STATE_BACKEND`: `database` (the default when `DB_BACKEND=supabase`), `file` (tests and local development only;
  refused at startup when `RENDER` or `K_SERVICE` is set).
* Startup with `database` probes `ai_settings_version()`. If migration 029 is missing: AI calls are refused with
  `ai_state_unavailable`, `/readyz` reports `ai_state: false`, and the error names the migration. **No file fallback.**
* Database outage at runtime:
  * budget reservation fails → the AI call is refused (fail closed; spending cannot be enforced);
  * settings: the last-known-good cache is used for at most 10 minutes and the response carries `stale: true`; a cold start with
    no cache refuses AI calls;
  * usage write fails → the settle RPC failed, so the reservation stays and the expiry sweep charges it in full later (safe);
  * circuit breaker: falls back to in-process memory (protective only, spends nothing), marked `shared: false` in `/ai/health`;
  * monitor: the scheduler pauses (cannot take or renew its lease); manual checks return 503.
  Supabase is also the learner database, so an outage already takes the application down; these rules only make the AI parts
  fail visibly instead of resetting.
* The embedding-job file fallback (S18) is reviewed in the same release: it should fail with 503 like generation jobs instead of
  writing a file the database never sees.

### 6.5 Rollback

* Code rollback: redeploy the previous release; it uses `/tmp` files again (empty, i.e. defaults). The new tables are untouched.
* Schema rollback: `029_ai_operational_state_rollback.sql` drops the functions and **renames** the tables
  (`*_rolled_back_029`) so every row is kept, and refuses to run twice (the 027 pattern).
* Restoring: rename back and re-apply 029's functions. No data transformation is involved.

---

## 7. Operational behaviour

| Question | Answer |
|---|---|
| Several backend instances | All read and write the same rows; budgets are exact (row lock); settings converge within 5 s; one scheduler via `ai_leases`; breaker shared with a 5 s cache |
| Concurrent reservations for the last tokens | Serialised by the `(day, task)` row lock; the first that fits wins; the rest are refused before the provider call |
| Daily reset | A new `(day, task)` row; past rows are history |
| Expired reservations | Charged in full by the sweep; corrected by a late settlement |
| Configuration versioning | `version` per key, compare-and-swap writes (HTTP 409 on a stale write), full audit row per change |
| Admin inspection | `GET /ai/budgets` reads `ai_budget_status(today)` (limit, reserved, consumed, remaining, open reservations); `GET /ai/routing` shows `version`, `updated_by`, `updated_at`; new `GET /ai/settings/audit?key=` |
| PostgreSQL outage | Section 6.4: AI calls fail closed, visible in `/readyz` and admin responses |
| After a deployment | Nothing to restore: the new process reads the same rows; the scheduler takes the lease after the previous holder's TTL |

Alternatives considered: a Render persistent disk (paid plan feature; keeps one instance's files across deploys but stays
single-instance, gives no atomic budget, no audit, and no protection for Cloud Run); Redis (new infrastructure and secret,
volatile by default, and the data must be in PostgreSQL anyway for audit and retention). Neither is preferable.

---

## 8. Testing strategy

All in CI against real PostgreSQL (the existing `postgres` job), plus unit tests with a fake repository.

| Scenario | Test |
|---|---|
| Last budget tokens under concurrency | 50 concurrent `ai_budget_reserve` calls over threads and two connections; granted sum ≤ limit; refused count exact |
| Restart during a reservation | Reserve, kill the worker, run `ai_budget_expire` after TTL: charged in full; late settle corrects to actual |
| Provider timeout after reservation | Settle with the conservative charge when no usage; with usage, the reported total |
| Success then accounting failure | Settle RPC fails; reservation expires; charged; no lost tokens; usage event written exactly once by the late settle |
| Duplicate accounting | Same reservation id settled twice, same usage id inserted twice: counted once |
| UTC midnight | Reserve at 23:59:59 UTC, settle at 00:00:05: charged to the reservation day |
| Admin settings across restart | Write, new process (fresh cache), read the same version |
| Routing override persistence and CAS | Two admins with the same version: one 200, one 409; audit rows for both attempts that changed data |
| Breaker persistence and expiry | Open on one connection, observed on another; half-open probe claimed by exactly one of N; stale claim released after cooldown; rows older than 1 h ignored |
| Monitor state persistence | Schedule and status survive a restart; two instances: only the lease holder probes |
| Database outage and recovery | Fake repository raising connection errors: AI call refused with `ai_state_unavailable`, no file written; recovery resumes without reset |
| Multiple workers on one model state | 20 concurrent `ai_model_record`: failure counts exact |
| Retention | `ai_usage_prune` and `ai_monitor_prune` keep exactly the window and the per-model cap |
| Migration and rollback | Apply 029 twice (idempotent); rollback keeps rows; second rollback refused; re-apply restores; drift check of every other table |
| Least privilege | `anon`/`authenticated` cannot read or execute; `service_role` cannot `INSERT/UPDATE/DELETE` directly |
| No secrets | `ai_setting_put` rejects key-shaped values; admin responses contain no secrets |

The production migration stage follows the 027 model (`m029` in `prod-db-migrations.yml`): pinned SHA-256, project fingerprint,
one transaction, object and grant checks, a functional check inside a rolled-back transaction, and a drift check.

---

## 9. Rollback and recovery

See 6.5. Additional points: the release can be rolled back in code without touching the schema; a data fault in a counter is
corrected by an audited adjustment (`ai_budget_settle` of a dedicated reservation), never by editing rows by hand; there is no
Supabase backup or PITR on the current plan (owner decision), so 029 must stay additive like 027.

---

## 10. Implementation phases and risk assessment

| Phase | Scope | Files and functions | Production change |
|---|---|---|---|
| 1 | Migration 029 SQL, rollback, PostgreSQL tests; `m029` guarded stage | `backend/migrations/proposed/029_ai_operational_state.sql`, `..._rollback.sql`, `migrations/verify/029_functional_check.sql`, `tools/prod_migrate.py` (`stage_m029`), `.github/workflows/prod-db-migrations.yml`, `tests/test_pg_ai_operational_state.py` | migration (owner-approved), no code behaviour change |
| 2 | Repository adapter and state backend selection | `db/supabase_repo.py` (`ai_setting_*`, `ai_budget_*`, `ai_usage_*`, `ai_model_*`, `ai_monitor_*`, `ai_lease_*`), new `ai/state_backend.py` (database and file implementations behind one interface), `ai/state_store.py` delegates | deploy |
| 3 | Budget ledger in the gateway | `ai/budget.py` (`reserve`, `settle`, `release`; remove `_seed`/`add`), `ai/gateway.py` (`_with_retry`, `run_chat`, `run_embedding`, `run_translation`, speech, rerank: one reservation per attempt), `ai/usage.py` (`record` → settle), `ai/jobs.py` recovery loop calls `ai_budget_expire` | deploy |
| 4 | Settings, audit and caches | `ai/state_store.set_routing/set_budget/update_model_state/set_monitor_settings`, `ai/router.configured_chain`, `ai/registry.is_enabled`, `admin_routes.py` (409 on CAS conflict, audit endpoint), web and mobile admin (show version, updated_by) | deploy |
| 5 | Model runtime, breaker, monitor, lease | `ai/gateway._update_status`, `ai/health.CircuitBreaker` (shared backend + cache), `ai/monitor.py` (`check_model`, `tick`, `start` with `ai_leases`, history), `ai/deployment.py` (lease replaces the file lock) | deploy |
| 6 | Usage reporting in SQL; retire files | `ai/usage.aggregate` → `ai_usage_summary`, `ai/insights.py`, `state_store.forget_user_usage`, embedding-job fallback, docs | deploy |

Risks and trade-offs:

* **Latency**: two extra RPCs per provider attempt (reserve, settle), tens of milliseconds against provider calls of seconds.
  The Render-to-Supabase latency is **UNVERIFIED** and should be measured in phase 2.
* **Fail closed**: AI features stop during a database outage instead of running unmetered. This is the intended trade.
* **Conservative reservations** for reasoning models can refuse a call near the limit that would have fitted; the remaining
  allowance is reported so the admin can see why.
* **Database growth** on the Free plan (3.2): monitor events are the main risk; mitigated by retention and the counters-only
  option.
* **Scope**: about 6 phases; phases 1-3 remove the HIGH risk (budgets); 4-5 remove the configuration and monitoring resets.
* **Migration risk**: additive only; same guarded process as 027; no backup on the current plan, accepted by the owner for 027.

Exact next step: implement phase 1 (migration 029 and its PostgreSQL tests) on a branch, rehearsed in CI only, and review it
before any production stage is prepared.
