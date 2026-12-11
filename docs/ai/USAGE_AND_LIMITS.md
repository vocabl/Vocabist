# Token usage, budgets and rate-limit policy

## What is recorded

One event per provider **attempt** (`ai/usage.py`, file store `usage.jsonl` per instance): provider, model (registry key),
`served_model` (the id the provider says answered), task, success, latency, `http_status`, `error_code`, `fallback`, `attempt`,
`retries` (same-model retries before it), `rate_limited`, user/admin/job/request ids. Never: keys, headers, prompts, answers.

Tokens come in two separate groups and are never added together silently:

| Group | Fields | When |
|---|---|---|
| reported | `prompt_tokens`, `completion_tokens`, `total_tokens` | the provider returned a usage object |
| estimated | `est_prompt_tokens`, `est_completion_tokens`, `est_total_tokens`, `tokens_estimated: true` | the provider returned none (about 4 characters per token) |

`tokens_used` is what counts against a budget (reported, else estimated). A call refused before inference (429, 401, 400,
connection failure) used nothing. A truncated answer is billed in full and is counted. The aggregate (`GET /api/admin/ai/usage`)
adds: reported and estimated totals and the share of calls that were estimated, per-model / per-provider / per-task buckets
(calls, failures, fallback calls, retries, rate-limit events, tokens, average latency), and `rate_limit_events`. Every
pre-existing key of that response is unchanged.

In the live smoke test (run 48634152347) all 8 chat/embedding calls carried provider-reported usage and none was estimated.

## Daily token budgets (`ai/budget.py`)

A soft limit per task per UTC day, off unless configured: `PUT /api/admin/ai/budgets` (admin), or
`AI_TOKEN_BUDGET_<TASK>` (e.g. `AI_TOKEN_BUDGET_VOCABULARY_GENERATION=2000000`). The gateway checks **before** a request: a
spent budget raises `BudgetExceeded` (`token_budget_exhausted`) without calling a provider. A request already in flight when the
limit is crossed completes, so a day can overshoot by one request. Counters are seeded from the usage log once per day, so a
restart does not return spent budget. The vocabulary-generation engine treats this code as fatal: the job stops with its
progress saved instead of retrying until the budget resets.

### Monitoring probes

Model-health probes (`MONITORING.md`) are logged as task `model_health_check`. They are left out of every normal statistic and shown
under `monitoring` in `GET /api/admin/ai/usage`, and they use their own daily budget (default 300,000 tokens), so monitoring can
neither hide in nor inflate the numbers for real traffic, and a spent monitor budget never blocks a user request.

### Per-instance scope

Counters, the usage log, the circuit breaker and the model-health state live in the instance's state directory and memory. With
several backend instances each has its own budget (a daily limit can be exceeded by up to the number of instances), its own breaker
and its own usage log, and the admin panel shows the instance that served the request. Distributed consistency is not implemented.
Run one backend instance where exact budgets matter. `GET /api/admin/ai/budgets` and `/ai/health` return a `scope` note saying this.

## Rate limits

NVIDIA's free endpoints are rate limited per API key; NVIDIA does not publish per-model limits (the commonly quoted figure is about
40 requests per minute, not a contract). Phase 1 made 604 calls at 20 requests per minute and never received a 429; it did receive
HTTP 503 `Overloaded` from one model (Kimi K3.1 Pro) when its router queue was full. The gateway:

* retries 429/5xx/connection errors on the same model a bounded number of times, with capped, jittered backoff, and treats `Retry-After`
  as the minimum wait (a `Retry-After` over 5 s is returned to the caller instead of slept on);
* after two 429s from one provider in one request, skips that provider's remaining models (`AI_RATE_LIMIT_SCOPE=provider` after one,
  `model` never);
* never retries a permanent error (400, 401, 403) and never falls back on one that another model would repeat;
* opens a per-model circuit after repeated endpoint failures (see `ARCHITECTURE.md`);
* records every 429 as `rate_limited` so the admin Usage screen shows the count.

The generation engine adds its own bounded waits and recovery on top (`VOCAB_GEN_*`); it is unchanged.

## Cost: what is and is not claimed

Kept apart on purpose (`ai/pricing.py`):

| Thing | Status in Vocabist |
|---|---|
| free-endpoint quota | a limit, not a price; described above |
| paid API pricing | none configured: NVIDIA publishes no per-token price for these endpoints, so `PRICES` is empty |
| estimated cost | produced only when a verified price (`source`, `verified_on`) **and** provider-reported tokens exist; labelled an estimate, never a bill |
| actual billed cost | not available: nothing collects billing data |

Every cost field therefore reads "unavailable" today, and both admin UIs say so instead of showing a number.
