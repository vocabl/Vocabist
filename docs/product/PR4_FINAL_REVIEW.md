# PR #4 final review (AI provider modernization, Phase 2)

Reviewer: Kiro, independent pass over the diff against `main` on branch `feature/ai-provider-modernization-phase2`, plus fixes made
on that branch. Method: code reading of the paths listed below, the existing test suite, new tests, GitHub Actions runs, and two
live runs against NVIDIA (smoke run 48634152347, re-benchmark run 48679888987). **Not done:** mobile emulator or device testing,
a staging deployment, any run against a real Supabase project, and a review of the vendored copy under `cloudflare-poc/`.

## Recommendation: CONDITIONAL GO (to merge as a draft-reviewed change; not to deploy blindly)

Conditions before a production deployment:
1. Deploy with **one backend instance** (Cloud Run `--min-instances 1 --max-instances 1`, Render already single) if exact daily budgets, one
   breaker view, shared admin overrides or the model monitor matter. `deploy.ps1` currently says `--max-instances 5`.
2. Read `GET /api/admin/ai/routing` on production first: a saved override for a task beats the new default (`docs/ai/TASK_ROUTING.md`).
3. `DB_BACKEND=supabase` stays set (it is in `render.yaml` and `deploy.ps1`); never set `VOCABIST_ALLOW_LEGACY_DB` in a deployment.
4. Migration 027 is optional for this PR (see below). Without it, generation jobs live in files on one instance.

## Findings

Critical: none found.

High
* **Per-instance state with `--max-instances 5`.** Circuit breaker (memory), token-budget counters, usage log, saved overrides, model
  status, the monitor and (without 027) job files are per instance. With several instances a daily budget can be exceeded by up to
  the instance count, an override saved on one instance is invisible on the others, and a job started on one instance cannot be
  polled from another. Not fixed in code; a shared store needs a migration and a design decision. **Documented** as a deployment
  restriction (`docs/ai/ARCHITECTURE.md`, `USAGE_AND_LIMITS.md`, `MONITORING.md`) and the API now says so (`scope` in `/ai/budgets`
  and `/ai/health`, and in the monitor panel). Distributed consistency is not implemented and not claimed.
* **Saved admin overrides beat the new defaults.** Documented in `TASK_ROUTING.md`; both admin UIs already label "Custom" /
  "custom override".

Medium (fixed)
* Circuit breaker: if a half-open probe never reported (unexpected exception or cancellation) its slot stayed taken forever, so the
  model was never tried again. Fixed with `probe_started` and release after one cooldown; test added.
* Web Platform health page compared lower-case statuses (`healthy`/`available`) while the backend sends `AVAILABLE`, so every model
  looked unhealthy. Fixed through `lib/client/health.ts` (case-insensitive, all seven monitor statuses); UI tests added.
* The Phase 1 harness test passed only because another test left state behind (the fake served 8-dimension vectors while the gateway
  now enforces the registered 2048). It declares its width explicitly now.
* Idempotent harness hooks: a second benchmark run in one process stacked wrappers and double-counted calls.

Medium (open)
* Without migration 027 the job store falls back to instance files: jobs do not survive a redeploy on an ephemeral disk (Render free)
  and are instance-local. `GET /api/admin/ai/jobs` reports `job_store`.
* `cloudflare-poc/` was not reviewed.

Low
* Monitor history is file based and per instance (7 days, 1,000 per model); statuses read UNKNOWN after the disk is replaced.
* The monitor probe shows endpoint availability for a 24-token request, not that a long vocabulary prompt will succeed.

## Areas reviewed and result

| Area | Result |
|---|---|
| Gateway, fallback, `Retry-After` (floor, over 5 s returned not slept), per-provider 429 skip | consistent with docs; covered by existing tests (green) |
| Token budgets | checked before a call, counters seeded from the usage log; per instance (above); monitor has its own budget |
| Registry integrity | 18 records: 7 active, 6 experimental, 5 retired; Ultra experimental and disabled; Embed 8B blocked (4096-d); Parse, Transcribe, GLiNER2 unregistered |
| Default routing | Super VL, Bolt, Inkling 2 Mini, Lightning; Riva, Embed 1B (2048-d), Magpie, Super VL vision unchanged; matches Phase 1 artifacts. Inkling config `reasoning_effort=low`, 6,000-token floor, 60 s, JSON mode (closure score 93.4) |
| Vocabulary generation | insert-only (`ingest_word(insert_only=True)` to `insert_word_if_absent`); `upsert_word` only on admin edits; AI words always REVIEW; re-verified live on an isolated fixture (0 curated words changed) |
| Unicode | headword keys NFC-normalised (`vocab_schema.normalize_headword`) |
| Job recovery and idempotency | lease, compare-and-swap and idempotency keys exist; PostgreSQL path tested in CI against real PostgreSQL |
| Authn and authz | all AI admin routes depend on `get_current_admin`; new monitor routes tested for 401 and 403, request bodies reject unknown fields, manual checks rate limited, changes audit-logged without keys |
| Secrets | log scan test, redaction test, Gitleaks clean; probe errors sanitised (160 characters, key-shaped text removed) |
| Mongo and Emergent | `get_db` refuses non-Supabase backends without `VOCABIST_ALLOW_LEGACY_DB`; CI uses `DB_BACKEND=mongo` only with that flag as an inert placeholder; Emergent appears only in tests that assert its absence |

## Migrations 027 and 028

Both are proposed (`backend/migrations/proposed/`), additive, idempotent, with rollbacks, and **not applied anywhere**.
* **027** (`ai_generation_jobs` plus six `ai_job_*` functions) is depended on only by the generation job store: `generation_job_store.PostgresJobBackend`,
  `db/supabase_repo.py` (`ai_job_*` RPC wrappers), `ai/jobs.get_store` and `POST /api/admin/ai/jobs/import-legacy`. Nothing else
  (registry, gateway, routing, monitor, embeddings, vocabulary content) depends on it. `get_store` probes for it and falls back to
  files, so this PR runs on the current schema. It is needed only for durable jobs and cross-instance leases.
* **028** (`word_key_repairs`, depends on 002) is used only by `tools/word_key_repair.py`; nothing in the API reads it.
* This PR adds **no migration**; the monitor deliberately uses files.

## Production configuration

Required: `DB_BACKEND=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `NVIDIA_API_KEY`, `ADMIN_EMAILS`. Optional: `AI_MONITOR_SCHEDULER=1`
on exactly one instance and the `AI_MONITOR_*` variables (`docs/ai/ENVIRONMENT.md`). Nothing was changed in any deployment or
secret store.

## Production safety statement

No production environment variable, database, migration, deployment, routing setting or secret was changed. Nothing was merged or
deployed. The live runs used the repository secret in CI only, against NVIDIA's API and an in-memory fixture.
