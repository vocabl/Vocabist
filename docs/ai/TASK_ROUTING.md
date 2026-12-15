# Task routing reference

`backend/ai/router.py` (`DEFAULT_ROUTING`) holds the defaults, `backend/ai/policy.py` the per-task execution policy. An admin
override (`PUT /api/admin/ai/routing`, stored in the AI state store) replaces the default chain for one task; clearing it
restores the default. These are the defaults in code on the Phase 2 branch. **Production keeps its current behaviour until this
branch is separately reviewed, merged and deployed**, and a persisted admin override on the production instance keeps winning
over a changed default.

| Task | Default chain (primary first) | Fallback | Output check |
|---|---|---|---|
| vocabulary_generation | **Inkling 2 Mini**, Lightning, Super VL (Bolt quarantined; order since PR #13, see `PR13_FINAL_RELEASE_READINESS.md`) | yes | JSON, usable rows |
| vocabulary_enrichment | Bolt, Super VL, Lightning | yes | JSON |
| advanced_vocabulary_analysis | Super VL, Bolt | yes | JSON |
| practice_generation | Super VL, Bolt, Lightning | yes | JSON |
| classification | Bolt, Lightning | yes | JSON |
| semantic_embedding | Embed 1B (v2) | **no** | vector width = 2048 |
| translation | Riva, Super VL, Bolt | yes | output language checked, untranslated input rejected |
| multimodal_learning (Visual Capture) | Super VL | none by design | JSON |
| long_document_analysis | Super VL, Lightning | yes | text |
| advanced_agentic_task | Super VL, Bolt | yes | text |
| ai_coach_advanced | Super VL, Lightning | yes | JSON |
| ai_coach | Super VL, Lightning, Bolt | yes | JSON |
| speech_synthesis | Magpie | none | non-silent audio |
| content_review | Super VL, Lightning, Bolt | yes | JSON (suggestions only; never publishes) |

What changed from the previous defaults, and why: vocabulary generation, enrichment and practice generation no longer put
Lightning first (Phase 1: 6 of 12 calls returned unusable JSON; 45 of 100 words in the engine run; stage-1 score 68.0 against 97.8
for Super VL and 92.9 for Bolt); Inkling 2 Mini joins vocabulary generation as the third option (12 of 12 valid calls at
`reasoning_effort=low`). Translation stays on Riva: the three models tested were within 4 chrF on one reference per sentence.
Embeddings stay on Embed 1B: Embed 8B retrieves better but its 4096 dimensions do not fit the stored column. Nothing else changed.

Defaults say nothing about **timeouts** because a timeout belongs to the model (`ModelSpec.timeout_s`), and the admin routing
view shows each chain member's timeout next to its role.

## Per-task policy (`ai/policy.py`)

`retries` (same-model, transient errors only; default 1 for chat, 2 for embeddings), `backoff_base_s`/`backoff_max_s`/`jitter`,
`output_validation`, `fallback`, `rate_limit_policy`, `usage_policy`. Every task has a row; the defaults reproduce the previous
gateway behaviour, so adding the table changed nothing until a row is edited.

## Override validation (when written, not when read)

Refused with HTTP 400 and the reason: unknown task; empty chain with the route enabled; more than 6 models; a model twice; an
unregistered, retired or blocked model; a model lacking the task's required capability; an embedding route with more than one
model, or a model with no stored embedding identity. Task and model identifiers must match `^[a-z][a-z0-9_]{0,63}$` /
`^[a-z0-9][a-z0-9._-]{0,63}$` (HTTP 422 otherwise). `{"chain": [], "enabled": false}` clears an override. Every change is logged
with the admin id. Only an admin session (`ADMIN_EMAILS`, optionally `ADMIN_USER_IDS`) can read or write any of this.

## Saved overrides versus the new defaults

The routing in force for a task is, in this order: (1) a saved admin override (`enabled: true`, non-empty chain), else
(2) `DEFAULT_ROUTING` in code. In database mode (production since migration 029) the override is the row
`public.ai_settings` with key `routing:<task>`; in local mode it is `routing.<task>` in `config.json` of the AI state
directory. Quarantined models (`router.TASK_QUARANTINE`) are removed from either. A saved override is **never** merged with, or
updated to, a new default. Consequences when this branch is deployed:

* An instance that has never saved an override for a task (the usual case) switches to the new default chain.
* An instance with a saved override for `vocabulary_generation` keeps its own chain. The Task Routing screen marks it **Custom**
  (web: Routing tab, State column "Custom"; mobile: Task Routing, "custom override" with a "Use default routing" button), so check for "Custom" before expecting
  the default order (Inkling 2 Mini first since PR #13). Production had no such override on 2026-12-14
  (`PR13_FINAL_RELEASE_READINESS.md`, section 10.1).
* An override that names a model which is now retired or blocked is not silently honoured at read time: the screen marks it
  "Invalid model" and the gateway skips an unusable model. Writes are validated in full (above).
* `{"chain": [], "enabled": false}` on `PUT /api/admin/ai/routing` clears an override and returns the task to the default.
* State is per instance. Several instances can therefore hold different overrides; see `ARCHITECTURE.md` (deployment scope).

Before deploying, read `GET /api/admin/ai/routing` on the target instance and look for `is_override: true`.
