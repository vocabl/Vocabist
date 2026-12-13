# AI admin: model diagnostics, retired models, AI Budgets and the Auto-Pinger

Branch `feat/ai-admin-diagnostics-budgets-monitor`. Repository change only: nothing here was run against production,
no setting was changed, no model was pinged, and the production scheduler stays off.

## Why the Android admin showed no AI Budgets entry

* The mobile app has no over-the-air updates (`expo-updates` is not installed; `app.json` only pins
  `runtimeVersion`). The JavaScript of the admin screens is inside the APK.
* Budgets and the model-health screen arrived on 2026-12-10 (`f253c51` budgets inside **AI Usage**, `d25a7af`
  **AI Model Health**). An APK built before that (the last one before them was built from `25e1d83` on 2026-12-09)
  has only Providers & Models, Task Routing and AI Usage without budgets: exactly what the app shows.
* Even in later builds there was no **AI Budgets** menu entry: the budget editor was a section at the bottom of
  AI Usage ("Requests, tokens, budgets, fallbacks"), with no reserved tokens, source, version or reset time.

This branch adds a dedicated **AI Budgets** screen (`frontend/app/admin/budgets.tsx`) and menu entry. It needs a
**new Android build** to appear on a device; nothing changes on an installed APK until then.

## Model facts, kept apart

`GET /api/admin/ai/models` returns `diagnosis` per model (`backend/ai/diagnostics.py`):

| Fact | Source |
|---|---|
| Enabled / disabled | the admin switch (and the registry default) |
| Configured | the provider key exists on the server |
| Available | the provider's last answer: available, unavailable, request rejected, rate limited, output rejected, credentials rejected |
| Healthy | the model-health monitor's last result, when the monitor has checked it |
| Retired | registry lifecycle (the provider ended the model, HTTP 410) |

Every failed call is stored as one sanitised line `"<code> HTTP <status>: <message> (<provider detail>)"` in
`ai_model_runtime.last_error` (no schema change). Keys, bearer tokens and Authorization values are removed twice
(provider layer and diagnostics). A failure after which the model did answer (429, a rejected request, an answer that
failed Vocabist's validation) is shown as **DEGRADED**, not UNAVAILABLE.

## Findings per model (from the code, the committed evidence and NVIDIA's documentation)

* **Nemotron 3.5 Bolt E4B** (`nvidia/nemotron-3.5-bolt-e4b`): the ID is current on build.nvidia.com; the request shape
  (`/v1/chat/completions`, `chat_template_kwargs.enable_thinking=false`, `stream=false`) matches the API reference and
  answered HTTP 200 in the Phase 1 benchmark (64/64). The registry capabilities (chat, reasoning, structured output,
  translation) are accurate and conservative (no vision). The production failures themselves were not readable from
  this environment. Before this branch any failure (including a rate limit or an answer rejected by JSON or language
  validation) set the status to UNAVAILABLE and stored only the message text, so "3 failures, unavailable" could not
  be told apart from an outage. The app now shows the code, HTTP status, reason and recommendation.
* **Nemotron 3.5 Embed 8B** (`nvidia/nemotron-3.5-embed-8b`): answers, returns **4096** dimensions (NVIDIA support
  matrix; Phase 1: HTTP 200, 4096). The store is `word_embeddings.embedding vector(2048)` with identity
  `nvidia/nemotron-3.5-embed-1b` / `v2`. It is blocked by `routing_blockers`, so the toggle answers 409 and
  `validate_chain` refuses it. Enabling it in place would mix embedding spaces. NVIDIA lists dynamic embedding sizes
  for this model, so a 2048-dimensional request might fit the column, but those vectors would still be from a
  **different model** and not comparable with the stored Embed 1B vectors. A safe switch needs a migration: a new
  identity (`EMBEDDING_IDENTITIES`, e.g. `v3`), re-embedding every word beside the v2 rows, verification, then
  changing `ACTIVE_EMBEDDING_KEY` and the semantic route in one release. The production embedding model is unchanged.
  Its "Ping OK" was misleading: Ping now reports `compatible_with_store: false` with the dimensions.
* **Rerank 1B / 8B** (`nvidia/nemotron-3.5-rerank-1b`, `-8b`): the admin **Ping** sent them a *chat completion*
  (`gateway.ping` had no rerank branch). The chat endpoint does not serve rerank models; its 404 or 422 answer is
  classified `model_unavailable` by the provider layer, which is exactly what the UI showed (the raw production answer
  was not readable from this environment).
  That failure was also written to the runtime status and counted toward the circuit breaker. The real rerank path
  (`/v1/retrieval/<model>/reranking`, `{"query": {"text"}, "passages": [{"text"}], "truncate": "END"}`) matches
  NVIDIA's reranking documentation and answered HTTP 200 in Phase 1. Ping and the monitor now share one request per
  capability (`monitor.probe_request`). Nothing in the product calls reranking (`gateway.run_rerank` has no caller);
  they stay experimental.

## Retired models

`kimi-k3`, `gpt-oss-20b`, `nemotron-embed` (`nvidia/nemotron-3-embed-1b`), `nemotron-super`
(`nvidia/nemotron-3-super-120b-a12b`) and `muse-glimmer` are `retired` in the registry with the reason. The backend
already refused enabling (409), routing (400), monitoring and resurrection through saved state; Ping now refuses them
without calling the provider. The mobile list moves them to a collapsed **Retired models** section. Nothing is deleted.
A saved routing override that still names a retired model is reported (`warnings`, `retired_models`) and the model is
skipped at run time; a chain with no usable model fails instead of silently switching.

## Auto-Pinger

Why it never ran: the scheduler only started with `AI_MONITOR_SCHEDULER=1`, which `render.yaml` does not set (the live
value was not readable here), and no admin control existed. The mobile screen only showed "Not running here".

Now (`backend/ai/monitor.py`):

| `AI_MONITOR_SCHEDULER` | Who decides |
|---|---|
| `1` / `true` / `yes` | always on (as before) |
| `0` / `false` / `no` / `off` | always off |
| unset (Render today) | the admin switch `monitor:global.scheduler_enabled`, **default off**, database mode only |

* The loop starts with the server in database mode but probes nothing and holds no lease while the switch is off;
  it re-reads the switch every 15 s and never acts on a stale settings copy during an outage.
* Only the holder of the PostgreSQL lease `monitor-scheduler` (60 s TTL) probes; a crashed leader is replaced.
* Retired and blocked models are never checked; experimental and disabled models only when an admin asks.
* Failing models back off exponentially: up to 5 minutes for transient failures, up to 1 hour for 404/410, rejected
  credentials or missing configuration. The `model_health_check` budget (default 300,000 tokens a day) pauses checks
  without a provider call.
* `GET /api/admin/ai/monitor` reports `policy`, `enabled`, `active`, the lease `leader` and an `explanation`.

Render: the service is one always-on web instance, so the in-process loop is supported there. On Cloud Run the
deployment check refuses it unless `VOCABIST_MAX_INSTANCES`/`VOCABIST_MIN_INSTANCES` declare an always-on topology,
because a scaled-to-zero instance runs no background loop.

## AI Budgets (mobile)

Per task: daily limit, source (admin / environment / built-in default), used today, reserved now and open
reservations, remaining, saved version, the UTC day and the time to the 00:00 UTC reset, and whether the ledger is
shared by every instance. The monitor's own budget is listed read-only. A change is confirmed, sent with the version
the screen showed (`expected_version`), and a newer database version answers 409: the screen reloads and says so. A
503 says the database is unavailable and nothing was saved. Nothing is changed locally.
