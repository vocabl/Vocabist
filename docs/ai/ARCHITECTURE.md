# AI provider architecture

Status: implemented on `feature/ai-provider-modernization-phase2`; not merged, not deployed.
Evidence for every model decision: `docs/product/AI_MODEL_AUDIT_PHASE1.md` and `backend/benchmarks/phase1/`.

## Layers

```
feature code (routes, jobs, admin)
   |
ai/tasks/*            one module per workload: builds the prompt, validates the answer
   |
ai/gateway.py         the single entry point: run_chat / run_json / run_embedding / run_translation /
   |                  run_speech / run_rerank. Retry, fallback, usage, status, budget, circuit breaker.
   |-- ai/router.py     which models, in which order (defaults + admin overrides + validation)
   |-- ai/registry.py   what each model is and what it can do (one record per model)
   |-- ai/policy.py     per-task retry/backoff/validation rules
   |-- ai/health.py     per-model circuit breaker
   |-- ai/budget.py     per-task daily token budgets
   |-- ai/usage.py      one event per provider attempt + aggregation
   |
ai/providers/nvidia.py   the only provider adapter: request normalisation, authentication, error mapping
   |
NVIDIA API Catalog       chat + embeddings (integrate.api.nvidia.com/v1), reranking (ai.api.nvidia.com/v1),
                         Magpie TTS (NVCF gRPC, grpc.nvcf.nvidia.com:443)
```

Nothing outside `ai/` calls a model directly. A feature asks the gateway for a **task**; the router decides which
**model** serves it.

## The provider interface (`ai/providers/base.py`)

| Method | Returns | Notes |
|---|---|---|
| `chat(spec, messages, temperature, max_tokens, expect_json, images)` | `{text, usage, served_model, raw}` | per-model request params (`reasoning_effort`, `chat_template_kwargs`) and an output floor (`min_output_tokens`) come from the registry record |
| `embed(spec, inputs, input_type)` | `{vectors, usage, served_model}` | the gateway rejects a vector whose length is not the model's registered dimensions |
| `speech(spec, text, voice, ...)` | `{audio, content_type}` | gRPC, not HTTP; silent audio is rejected |
| `rerank(spec, query, passages)` | `{rankings: [{index, logit}], usage}` | its own URL and body; no task routes to it |

Every failure is raised as a normalised error (`ai/errors.py`) carrying `code`, `fallbackable`, `retry_after` and
`http_status`, so the gateway never guesses from raw HTTP or SDK exceptions. The API key is read from the environment
in the provider, sent only in an `Authorization` header (or gRPC metadata) and appears in no log, error, usage event
or admin response (all tested).

Specialist endpoints are separate methods, not forced into a chat-completion shape: reranking and speech have
their own request and response formats. Nemotron Parse, Nemotron Transcribe and GLiNER2 PII have **no adapter**:
their hosted request format could not be verified (Parse, GLiNER2) or no hosted endpoint exists (Transcribe); see
`docs/product/AI_MODEL_AUDIT_PHASE1.md`.

## Fallback architecture

One request to `run_chat` (and `run_json`, `run_translation`) does this, in order:

1. **Resolve the chain** for the task: configured chain (admin override, else the default), then drop every model that is
   retired, blocked (`routing_blockers`), disabled, lacking the task's required capability, or whose provider has no key.
2. **Budget check.** If the task's daily token budget is spent, raise `BudgetExceeded` **before any provider call**.
3. **Circuit breaker.** A model with an open circuit is passed over (logged, returned in `result.skipped`). If every model in
   the chain is open the breaker is ignored for this request: one probe is better than certain failure.
4. **Call the model** with its own timeout. A transient error (429, 5xx, connection) is retried on the **same** model up to the
   task's retry count, with exponential backoff capped at 8 s, +/-25% jitter, and the provider's `Retry-After` as a floor.
   A `Retry-After` longer than 5 s is not slept on inside a request: the error carries `retry_after` and the caller decides.
5. **Validate** the answer: JSON parse for structured tasks, task validators (translation language check, usable rows).
   A rejected answer counts as a failed attempt.
6. **Fall back** only for errors that say another model might succeed:

   | Error | Same-model retry | Next model | Opens circuit |
   |---|---|---|---|
   | 429 rate limit | yes (bounded) | yes; after 2 in one request the provider's remaining models are skipped | no |
   | 5xx, connection error | yes (bounded) | yes | yes |
   | timeout | no | yes | yes |
   | 404 / 410 model unavailable | no | yes | yes |
   | malformed or truncated output | no | yes | no |
   | 400 bad request | no | **no** (another model would fail the same way) | no |
   | 401 / 403 / missing key | no | other providers only | no |

7. **Record.** Every attempt, failed or not, is one usage event (model, served model, HTTP status, retries, tokens, latency,
   rate-limit flag, whether it was a fallback). A fallback is also logged (`ai fallback: task=... served by ... after ...`) and
   returned (`fallback_used`, `attempts`, `skipped`).

Embeddings never fall back: vectors from different models are not comparable. A failure is an error, not a different vector.

## Circuit breaker (`ai/health.py`)

Counts consecutive failures that mean the **endpoint** is unhealthy (timeout, connection, 5xx, 404/410). After
`AI_CIRCUIT_THRESHOLD` (default 5) the model is skipped for `AI_CIRCUIT_COOLDOWN_S` (default 60 s); then one probe is let
through (half-open); success closes it. In-process only, never persisted; `AI_CIRCUIT_BREAKER=0` disables it. Phase 1
measured an endpoint that hung for about 3 minutes per call (Inkling 2 Small); without a breaker every request pays that.

## Deployment scope: one instance, or accept per-instance state

Everything below is **per backend instance**: the circuit breaker (memory), the daily token budgets and their counters (seeded from
this instance's usage log), the usage log and model status (`ai/state_store.py` files), saved routing and budget overrides
(`config.json`), the model-health monitor state and history, and (until migration 027 is applied) the generation job files.

* `render.yaml` runs one instance: nothing here is inconsistent between instances, but the state directory is `/tmp` without a
  persistent disk, so every deploy or restart resets it: saved overrides, admin budgets, usage and budget counters, breaker and
  monitor state. Generation jobs are the exception since migration 027 (PostgreSQL).
* `deploy/cloud-run/deploy.ps1` allows `--max-instances 5` and `--min-instances 0`. With more than one instance, each has its own
  budget (a daily limit can be exceeded by up to the instance count), its own breaker (one instance can be skipping a model another
  keeps hitting), its own overrides (an admin change reaches only the instance that served the request, and is lost with that
  instance's disk), and its own usage numbers. With scale to zero the monitor does not run between requests.
* Distributed consistency is **not implemented** and no document or screen claims it. Where exact budgets, one routing view or the
  monitor matter, run one instance (`--min-instances 1 --max-instances 1`), or accept and monitor the differences. The admin API
  says "per instance" in `GET /ai/budgets` and `/ai/health` (`scope`), and the Model health panel repeats it.
* H-1 implementation (branch `feat/h1-durable-operational-state`, migration 029 proposed, not applied): in database mode the
  settings, budget ledger (atomic reservations), usage, model runtime state, circuit breaker and monitor state are shared in
  PostgreSQL and survive deploys and restarts; the per-instance limits above then apply only to caches (5 s). Until 029 is
  applied and that release is deployed, production still has the per-instance behaviour described here. See
  `DURABLE_OPERATIONAL_STATE_DESIGN.md` and `H1_PRODUCTION_MIGRATION_AND_ROLLBACK_RUNBOOK.md`.
* Budget scope: every gateway provider attempt (chat, JSON, translation, embeddings, rerank, speech synthesis, admin
  ping) and every monitor probe reserves first. Outside the token ledger: pronunciation assessment (`ai/speech_assessment.py`,
  Azure Speech, optional, rate-limited per user, not token-billed) and the offline benchmark tools in `backend/tools/`.

## What this is not

No second gateway, no new provider SDK, no new database table: usage, configuration and breaker state stay in the
existing per-instance file store (`ai/state_store.py`). That store is per process; moving usage to PostgreSQL is a
separate decision (see the Phase 2 report, "Known limitations").
