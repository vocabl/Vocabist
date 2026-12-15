# AI operations: retiring a model, onboarding a provider or model, rolling back

Nothing here is executed by the Phase 2 branch. Each procedure is a change a person makes and reviews.

## Retiring a model

Trigger: the provider answers HTTP 410 for a model id (not one 404, not a timeout), or announces an end-of-life date.

1. **Confirm** with two calls at different times (admin Providers & Models, "Ping", or the targeted-probe workflow). One failed probe is
   not a retirement: Phase 1 saw timeouts and HTTP 503 from models that were healthy.
2. **Mark it** in `ai/registry.py`: set `retired="HTTP 410, end of life <date>"`. Keep the record, the key and the provider id: usage
   events, job history, stored embeddings and admin overrides refer to them. Do not delete it.
3. **Remove it from `DEFAULT_ROUTING`** and from any chain in `docs/ai/TASK_ROUTING.md`. The router already ignores retired models,
   and the admin API refuses to put one in a chain (400) or enable it (409), so a stale override cannot revive it.
4. **Choose its replacement from evidence**, not from the catalogue: the same task benchmark (`tools/ai_model_benchmark.py` or the
   targeted-probe tool) on the candidate, then the registry record and a routing change.
5. **Embeddings are special**: a retired embedding model leaves vectors behind. Keep its identity in `EMBEDDING_IDENTITIES`, never read
   those vectors, and follow `EMBEDDING_STRATEGY.md` for the replacement.
6. Regenerate `ai/benchmark_summary.json` if artifacts changed; run the backend tests (`test_ai_registry_phase2.py` pins the retired set).

A model is **disabled** (admin toggle) rather than retired when it is temporarily unusable: the switch is reversible and leaves
no code change.

## Onboarding a model on an existing provider

1. **Verify the hosted endpoint** with a real call; a catalogue page is not evidence. Record the exact model id from `/v1/models`.
2. **Measure it with the existing harness** on the workload it would serve (vocabulary: 12 samples, then 30 for finalists; use the
   documented request controls, e.g. `reasoning_effort`, and an adequate `max_tokens`; measure latency as network time).
   Run through `.github/workflows/ai-targeted-probes.yml`; artifacts are committed under `backend/benchmarks/`.
3. **Add the record** to `ai/registry.py` with the verified settings only (`request_params`, `min_output_tokens`, `timeout_s`,
   `embedding_dims`), `experimental=True`, `enabled=False`, and `routing_blockers` if it cannot be used safely yet.
4. Regenerate `ai/benchmark_summary.json`; add registry tests (identifiers, settings reach the request, evidence matches the artifacts).
5. **Promote** by adding it to a default chain only with evidence on that task, in a reviewed change; or let an admin enable it and add
   it to a chain through the admin API (validated, logged).
6. Run the gateway smoke test (`.github/workflows/ai-gateway-smoke.yml`) and keep its artifact.

## Onboarding a new provider

1. Write an adapter in `ai/providers/` implementing the methods of `BaseProvider` it supports; normalise errors to `ai/errors.py` and set
   `http_status` and `retry_after`. Send credentials server-side only; never log request headers, bodies or keys.
2. Register it in `ai/providers/__init__.py`, add its credential check to `registry.provider_has_key`, its endpoints to
   `registry.provider_endpoints`, and its variables to `docs/ai/ENVIRONMENT.md`.
3. Add provider-level limits to `registry` metadata (`rate_limit`) only if documented; `ai/pricing.py` only with an official price page.
4. Offline tests for the adapter (request shape, error mapping, no key in errors), a live smoke test, then models as above.
5. A specialist endpoint (a different request/response shape) gets its own method, not a chat-completion disguise.

## Rolling back

| Change | Rollback |
|---|---|
| A routing override | admin "Use default routing" (or `PUT {chain: [], enabled: false}`); effective immediately |
| A model enabled by mistake | toggle it off; it leaves every chain |
| A budget set too low | set it to 0 (no limit) |
| The Phase 2 code (after a future merge and deploy) | redeploy the previous image; the new state-store keys (`budgets`) are ignored by older code, usage events gain fields that older readers ignore, and no database schema changed |
| Default routing change | revert the commit of `DEFAULT_ROUTING`; an admin override is unaffected either way |
| Vocabulary generation after PR #13 (Inkling first, Bolt quarantined) | see "Vocabulary generation rollback" below: routing-only first, the previous image only if the code is at fault |
| An embedding model switch | see `EMBEDDING_STRATEGY.md`: switch the active identity back; the previous vectors were never deleted |
| Database selection | unchanged in production: `DB_BACKEND=supabase` was already set; a deployment without it now fails to start instead of using MongoDB |

### Vocabulary generation rollback (PR #13)

PR #13 changes the vocabulary default to Inkling 2 Mini → Lightning → Super VL and quarantines Bolt for that task. There
are two rollbacks, and they are not equivalent.

1. **Routing only (preferred; keeps the Bolt quarantine).** No deploy is needed, and it takes effect within the 5 s
   settings cache. Either:
   * save the vocabulary override `nemotron-super-vl, inkling-2-mini, nemotron-lightning` (the pre-PR #13 order without
     Bolt) on the Task Routing screen or with `PUT /api/admin/ai/routing`; or
   * disable Inkling 2 Mini. The toggle is global, but by default Inkling is only in the vocabulary chain, which keeps
     Lightning → Super VL.

   Bolt stays out either way. The PR #13 code drops it from any chain and `PUT` refuses a chain that contains it (400).
   Undo the change with "Use default routing" or the toggle.
2. **Previous application image (`6e56fcd`).** Use this only if the PR #13 code itself is at fault. No schema changed, so
   it is safe for data. **It does not preserve the quarantine.**
   * Its default puts Bolt second.
   * Bolt's degraded HTTP 400 ended jobs as `provider_configuration` there.
   * An admin can choose Bolt for a job again.

   To limit that, first save a Bolt-free vocabulary override (for example `inkling-2-mini, nemotron-lightning,
   nemotron-super-vl`), then redeploy. The old image honours a saved override exactly, so Bolt stays out of the chain,
   though not out of a job that explicitly asks for it. Clear the override with "Use default routing" when PR #13 is
   deployed again.

## Post-release verification (read-only)

After a routing change or deploy, run **Production database migrations** with stage `jobs-audit`. It is read-only
and needs no confirm word. Its AI section in `jobs-audit.json` and the log reports:

* **`vocabulary_generation_override_chain`:** a saved override, or null when the default applies.
* **`model_enabled_flags`:** enabled flags saved per model.
* **`vocabulary_generation_since_pr13` and `bolt_vocabulary_generation_since_pr13`:** calls, successes and
  fallbacks per model since `PR13_DEPLOYED_AT`. Bolt must be `{}`.
* **`tasks_since_pr13`:** calls per task and model, to confirm that the other tasks keep their routes.
* **`reservations_reserved_past_expiry` and `reservations_finalized_without_time`:** both must be 0, or be
  explained by the recovery loop's next pass.

Content after a Track B import: **Production content v2**, stage `audit` (all three kinds in one run, read-only). See
`docs/TRACK_B_OPERATIONS_RUNBOOK.md`.
