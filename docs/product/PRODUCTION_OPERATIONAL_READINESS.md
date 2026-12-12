# Vocabist production operational readiness

Date: 2026-12-12. Repository: `main` at `f78be94` (PR #4 merge); follow-ups on PR #5 (`fix/ai-ops-audit-followups`, draft).

Evidence labels: **WORKFLOW/DB** protected production workflow output; **RECORD** GitHub deployment record; **CI** automated
tests (mocked provider or local PostgreSQL); **CODE** source review; **OWNER** reported by the owner, not observed by the
release tooling; **UNVERIFIED** not observable with the access available.

## 1. Executive summary

The database, migrations and durable generation-job storage are in good order and verified through protected workflows. The
backend is deployed at the merged commit and healthy. Three things keep this from an unconditional GO: AI budgets and admin
settings are not durable (H-1, they reset with every deploy or restart), the live Render and Cloud Run topology and environment
cannot be observed from the release tooling, and background model monitoring is not enabled in the declared configuration.

**Overall: CONDITIONAL GO.**

## 2. Architecture overview

* FastAPI backend in one Docker container, one uvicorn process (`backend/Dockerfile` `CMD`, no `--workers`). **CODE**
* Supabase PostgreSQL 17.6 (Free plan; no scheduled backups or PITR, owner decision). **WORKFLOW/DB**, **OWNER**
* AI provider: NVIDIA hosted endpoints through `ai/gateway.py`, models in `ai/registry.py`, routing in `ai/router.py`. **CODE**
* Render web service `vocabist-api-staging` (the production API). **RECORD**
* Admin web (`apps/admin-web`) is documented as not yet deployed (`docs/ADMIN_WEB_DEPLOYMENT.md`); the mobile admin is in the app. **CODE**

## 3. Database and migration status

| Item | State | Evidence |
|---|---|---|
| Migrations 001-024, 020 | all applied as reviewed (classifier class A), nothing to apply | WORKFLOW/DB [48941382989](https://github.com/vocabl/Vocabist/actions/runs/48941382989) (2026-12-12, `main` `f78be94`) |
| Migration 025 (`user_avatars`) | present (applied earlier by the owner, outside the reviewed sequence) | WORKFLOW/DB 48703085511 |
| Migration 027 | **applied and verified** 2026-12-11 | WORKFLOW/DB [48749705200](https://github.com/vocabl/Vocabist/actions/runs/48749705200): `confirm=apply-027`, fingerprint `37c182885dce` = audit [48708812882](https://github.com/vocabl/Vocabist/actions/runs/48708812882); one transaction; objects, grants and a rolled-back functional check passed; 0 rows left; no other object or row count changed |
| Migration 028 | **not required** for the 1,001 words audited on 2026-12-11 (0 repairs, 0 conflicts, 0 non-ASCII headwords) | WORKFLOW/DB 48708812882. **Limitation:** there are now 5,687 words; a fresh `ai-audit` ([48944955767](https://github.com/vocabl/Vocabist/actions/runs/48944955767)) is waiting for approval |
| Public tables | 29, all with RLS enabled, no policies, no client-role table privileges | WORKFLOW/DB 48941382989 (RLS, counts); grants per 48703085511 and 48749705200 |
| Data checks | 0 duplicate daily plans, 0 duplicate attempts or completions, 0 invalid dates; 13 sessions, all hashed | WORKFLOW/DB 48941382989 |
| Backups / PITR | **not available** on the Free plan; no independent dump taken | OWNER, recorded in `AI_FINALIZATION_AND_MIGRATION_READINESS.md` |

## 4. AI job storage

* `ai_generation_jobs` holds **51** records; `words` grew from 1,001 (2026-12-11) to **5,687** (2026-12-12). **WORKFLOW/DB** 48941382989
* Database-enforced: one active job per settings, one job per (admin, idempotency key), `valid_count ≤ requested_count`, a
  RUNNING job has a worker, status in the six allowed values. Constraints and indexes present. **WORKFLOW/DB** 48941382989
* Not yet checked in production: stale RUNNING leases, timestamps, terminal jobs holding a lease, record/column consistency.
  The read-only `jobs-audit` stage that checks these is on PR #5 and runs only from `main`. **CI** (rehearsed, 0 violations)
* Live API store selection: `job_store.kind = database`, `durable = true`, `legacy_pending = 0`, and a completed 100-word job.
  **OWNER**
* Legacy files: lived in `/tmp` and were discarded by the deploy; the import endpoint is admin-only, dry run by default,
  insert-only. **CODE**; not run.

## 5. End-to-end generation lifecycle

Code path (**CODE**):

1. `POST /api/admin/ai/jobs` (`admin_routes._start_generation_job`) validates the `Idempotency-Key`, calls
   `ai/jobs.create_generation_job`: derives the settings signature, refuses a second active job with the same settings (409),
   builds the record (`vocab_generation.new_job_record`, status QUEUED) and calls `ai_job_create`.
2. `jobs._start` launches `_run_job`: `GenerationEngine.run` claims the job through `ai_job_cas` (status RUNNING, `worker_id`,
   900 s lease), renewing the lease on every write.
3. Each batch: `ai/jobs._generate` → `ai/tasks/vocabulary.generate` through the gateway route (default `vocabulary_generation`
   chain); entries are validated (`content_validation`), de-duplicated against the library and the job's own words (canonical
   keys, inflections, accent variants), and inserted with `content_ingest.ingest_word(insert_only=True)` →
   `insert_word_if_absent`, always `REVIEW` and `AI_GENERATED`.
4. Progress and token counters are written with each batch (`ai_job_cas`); a stale writer gets no row and stops.
5. The run ends COMPLETED (target reached) or PARTIAL / FAILED with a stop reason; `ai_job_cas` never reopens a COMPLETED or
   CANCELLED job.
6. Recovery: `jobs.recovery_sweep` (every 60 s) resumes QUEUED/RUNNING jobs whose lease expired; graceful shutdown releases
   leases so the next instance continues at once.

Local verification (**CI**, PostgreSQL job, last run on PR #5 head `6b80b8f`: 159 passed + 2 passed, 0 failed):

| Lifecycle step | Test |
|---|---|
| create, persist, retrieve; idempotent create | `tests/test_pg_generation_jobs.py`, migration functional check (`027_functional_check.sql`) |
| worker claims exactly once | `test_two_instances_run_a_job_exactly_once` (PostgreSQL), `test_two_worker_processes_claim_a_job_exactly_once` (files) |
| lease maintained, expiry, takeover, stale worker refused | `test_lease_expiry_takeover_and_the_stale_worker_cannot_write`, `test_worker_that_lost_its_claim_stops_without_writing` |
| valid words saved, REVIEW / AI_GENERATED, no overwrite | `test_generation_against_2500_existing_words`, `test_word_committed_by_an_admin_during_the_save_is_refused_by_postgres`, `test_Q_every_generated_word_is_review_and_ai_generated` |
| recovery without duplicate insertion | `test_restart_recovery_adopts_words_saved_before_the_crash`, `test_recovery_after_restart_completes_without_double_counting` |
| COMPLETED cannot be reopened | `test_terminal_status_is_immutable_in_the_store`, functional check |
| database unavailable | `test_store_outage_during_a_write_is_retried`; store selection never falls back to files on an outage (`test_a_database_outage_is_never_a_silent_switch_to_files`, PR #5) |

Live evidence: 100-word runs through the real engine in the benchmark (isolated in-memory library, never production; three
fixtures) and the owner's production job (**OWNER**). A controlled 5-word production job is planned in section 14 and needs
explicit approval.

## 6. Monitoring and scheduler

* Implemented and tested (**CI**): seven statuses, thresholds, recovery, 429 / `Retry-After`, backoff with jitter,
  concurrency caps, overlap prevention, budget pause, retention, admin API.
* Scheduler starts only with `AI_MONITOR_SCHEDULER=1` **and** a declared single always-on instance (`ai/deployment.py`). **CODE**
* `render.yaml` does **not** set `AI_MONITOR_SCHEDULER`: as declared, background monitoring is **not running**; live value
  **UNVERIFIED**.
* A failed cycle is logged and the loop continues; a restart keeps the schedule only within the same state directory, which on
  Render is `/tmp` (lost on deploy). **CODE**, **CI**
* Monitor state and history are per instance and not durable (H-1). The scheduler does not touch the database, so a database
  outage only affects probes indirectly (budget seeding from files).

## 7. Usage accounting and budgets

* Per-task accounting with reported and estimated tokens kept apart; failed and retried calls counted. **CI**
* Monitor usage separated (PR #5 stores it in its own file). **CI**; not deployed.
* **H-1**: daily counters are rebuilt from `/tmp` logs; admin budgets, routing overrides and model toggles are in `/tmp`
  `config.json`. A deploy or restart resets all of them. **CODE**
* Budgets are soft: concurrent in-flight calls can overshoot. **CODE**
* Design for both: `docs/ai/DURABLE_OPERATIONAL_STATE_DESIGN.md` (PostgreSQL, atomic reservations).

## 8. Deployment topology

| Component | Declared configuration | Live verification | Risk | Required action |
|---|---|---|---|---|
| Render instances | one (no `numInstances`/scaling in `render.yaml`) | **UNVERIFIED** (no Render access) | per-instance state diverges if scaled | owner confirms "Instances: 1" in the Render dashboard |
| Render disk | none; state in `/tmp` (`Dockerfile`) | **UNVERIFIED**; `docs/RENDER.md` records the reset | H-1 resets | H-1 design; no disk change |
| Uvicorn workers | 1 (`Dockerfile` `CMD`) | consistent with RECORD of the deployed commit | low | none |
| Render deployment | `autoDeployTrigger: commit`; `[skip render]` honoured on this service | RECORD 8467441795: `f78be94`, success 2026-12-11 09:33 UTC (manual); the merge caused no deployment | low | keep `[skip render]` in commit titles |
| Health | `/healthz`, `/readyz` | WORKFLOW/DB 48755502170, 48941382989: 200 / 200 with database true | low | none |
| Cloud Run instances | `deploy.ps1`: min 0, max 1, more refused without `-AcceptPerInstanceState`; it writes `VOCABIST_*_INSTANCES` | **UNKNOWN** whether a service exists or how it was last deployed (the previous script used max 5) | per-instance state, scheduler refused | owner confirms whether Cloud Run is in use; if yes redeploy with the new script or delete the service (owner decision) |
| Scheduler | needs `AI_MONITOR_SCHEDULER=1`; not in `render.yaml` | **UNVERIFIED** | no background monitoring | owner decision after PR #5 and H-1 phase 5 |
| `AI_REQUIRE_SINGLE_INSTANCE` | not set in `render.yaml` or `deploy.ps1` | **UNVERIFIED** | multi-instance would only warn | optional: set to `1` (owner decision; on Render it passes because `RENDER` means one instance) |
| AI state storage | files in `/tmp` | CODE | **H-1** | H-1 phases 1-4 |
| Job storage | PostgreSQL (027) | WORKFLOW/DB (table, 51 rows); OWNER (`kind=database`) | low | `jobs-audit` after PR #5 |

## 9. Security and access controls

* All admin AI endpoints require an admin session (`get_current_admin`, `ADMIN_EMAILS`, optional `ADMIN_USER_IDS`); 401/403
  tests for the monitor endpoints. **CI**
* No provider key or connection detail in any admin response, artifact or log examined; error text is sanitised. **CI**,
  **WORKFLOW/DB** (artifacts scanned)
* Database: RLS on every public table, no policies, no client-role privileges; 027 functions `SECURITY INVOKER`, service_role
  only. **WORKFLOW/DB**
* Production database access only through the protected `vocabist-production-db` environment (branch `main`, reviewer
  `vocabl`); every run in this release was approved by the owner. **RECORD**
* Gitleaks passes on `main` and PR #5. **CI**
* Note: `service_role` has direct `UPDATE` on `ai_generation_jobs` (finding L-1); auth rate limiters are per process memory.

## 10. Known risks

| ID | Severity | Risk |
|---|---|---|
| H-1 | HIGH | Budgets, admin limits, routing overrides, model toggles, breaker and monitor state reset on every deploy or restart |
| M-2 | MEDIUM | Budget overshoot by concurrent in-flight calls |
| M-3 | MEDIUM | Background monitoring not enabled (declared) |
| M-4 | MEDIUM | Cloud Run existence and limits unknown |
| R-1 | MEDIUM | No database backups or PITR (accepted by the owner) |
| R-2 | MEDIUM | Supabase Free projects pause after a week of low activity (Supabase knowledge base); a paused project takes the app down |
| L-1 | LOW | Direct `UPDATE` on the job table by service_role |
| L-2 | LOW | `usage.jsonl` unbounded and read whole |
| L-3 | LOW | Word-key audit predates 4,686 new words |
| R-3 | LOW | Production routing overrides unknown; very likely the code default since the 2026-12-11 deploy wiped `config.json` (inference) |

## 11. Test evidence

* Backend on PR #5 head `6b80b8f`: **1,462 passed, 0 failed** (mocked provider). PostgreSQL job: 159 passed (2 deselected) and
  2 passed (8 deselected), including the 027 and `jobs-audit` rehearsals. Real-API stack: 101 + 17 + 24 passed. Docker and
  PowerShell checks passed. Gitleaks passed. **CI** ([run 48945154781](https://github.com/vocabl/Vocabist/actions/runs/48945154781))
* Frontend on `d81e7e9`: 374 passed; admin web: 25 + 34 passed, lint, typecheck and build clean. **CI**
* Live provider: benchmark runs 48679888987 and 48688343403 (853 calls), smoke run 48634152347. Not repeated.
* Not tested: live admin API from the release tooling, a production generation job by the tooling, multi-instance behaviour,
  mobile on a device, a live 429.

## 12. Release blockers

None block operating the current release. Blocking an unconditional GO: H-1 unresolved; topology facts (Render instance count,
Cloud Run) unverified; `jobs-audit` not yet run in production.

## 13. Recommended remediation sequence

1. Approve the read-only `ai-audit` [48944955767](https://github.com/vocabl/Vocabist/actions/runs/48944955767) (word keys over 5,687 words).
2. Review and merge PR #5 (`[skip render]`), then run `jobs-audit` (read-only, approval).
3. Owner confirms in the Render dashboard: instances = 1, no disk, whether `AI_MONITOR_SCHEDULER` is set; and whether a
   Cloud Run service exists.
4. Approve and run the controlled 5-word job (section 14).
5. Implement H-1 phases 1-3 (migration 029 and the atomic budget ledger), then 4-5.
6. Then decide on `AI_MONITOR_SCHEDULER=1`.

## 14. Controlled production generation test (plan; **not executed**, needs explicit approval)

| Setting | Proposed value | Why |
|---|---|---|
| Endpoint | `POST /api/admin/ai/jobs` with the owner's admin session and an idempotency header (the `Idempotency-Key` value `verify-5w-20261212`, 8-128 characters) | the normal admin workflow; a retried request returns the same job |
| Body | `{"count": 5, "cefr": "B1", "topic": "kitchen", "part_of_speech": "noun", "enrichment_level": "standard", "token_budget": 15000}` | at most 5 new words; a narrow but unsaturated setting; settings unlikely to collide with an active job |
| Model | none forced: the `vocabulary_generation` route on the instance (code default Super VL, Bolt, Inkling 2 Mini, Lightning; saved overrides **UNVERIFIED**) | tests the real route |
| Expected tokens | about 1,000-2,500 for 5 new words (Phase 2: 195-400 tokens per new word); worst case a few failed batches, capped by `token_budget` 15,000 | the job stops at the cap |
| Expected result | COMPLETED with `valid_count = 5`, words in REVIEW / AI_GENERATED | |

Verification after the run (all read-only): `GET /api/admin/ai/jobs/{id}` (status, `valid_count`, tokens, `model_calls`,
fallbacks, log); `GET /api/admin/ai/jobs` (`job_store.kind = database`); the `jobs-audit` stage (job count 52, no violations, no
stale lease). Nothing is deleted.

## 15. Go / no-go

| Area | Decision |
|---|---|
| Database | **GO** (no backups: accepted risk) |
| Job storage | **CONDITIONAL GO** (`jobs-audit` pending) |
| AI generation | **CONDITIONAL GO** (engine verified in CI and benchmark; production job by the owner only) |
| Monitoring | **CONDITIONAL** (implemented; not enabled; state not durable) |
| Budgets and usage | **NO-GO for relying on budgets as a spending control** until H-1; accounting itself works within one process lifetime |
| Deployment | **CONDITIONAL** (Render record and health verified; instance count and Cloud Run unverified) |
| **Overall production operational readiness** | **CONDITIONAL GO** |
