# AI platform finalization and migration readiness (PR #4)

## Current status (2026-12-12): released; migration 027 applied

| Item | State | Evidence |
|---|---|---|
| PR #4 | **Merged** | merge commit `f78be94` (2026-12-11 03:49 UTC, title contains `[skip render]`), tree identical to the PR head `d81e7e9` |
| Migration 027 | **Applied and verified** | protected run [48749705200](https://github.com/vocabl/Vocabist/actions/runs/48749705200): `confirm=apply-027`, fingerprint `37c182885dce` matched the read-only audit [48708812882](https://github.com/vocabl/Vocabist/actions/runs/48708812882); one transaction; table, RLS without policies, 5 indexes, 9 constraints, 6 `SECURITY INVOKER` functions, service_role SELECT/INSERT/UPDATE without DELETE, no client-role access; functional check rolled back, 0 rows left; no other schema object or row count changed |
| Migration 028 | **Not required, not applied** | 0 of 1,001 words needed repair (run 48708812882); re-check over the current 5,687 words in a newer `ai-audit` run |
| Backend deployment | `f78be94` live on Render (manual deploy by the owner, 2026-12-11 09:32 UTC) | Render deployment record 8467441795; the merge itself caused no deployment |
| Health | `/healthz` 200, `/readyz` 200 with the database check | runs 48755502170 and [48941382989](https://github.com/vocabl/Vocabist/actions/runs/48941382989) |
| Job store | table `ai_generation_jobs` holds **51** records (run 48941382989, 2026-12-12); words grew from 1,001 to 5,687 | job invariants: read-only `jobs-audit` stage (prepared on `fix/ai-ops-audit-followups`, runs from `main` only) |
| Live `job_store` | owner reported `kind=database, durable=true, legacy_pending=0` and a completed 100-word job | API evidence from the owner; not observed by the release tooling |

Production job storage architecture: the API's `ai/jobs.get_store` probes `ai_job_list`; when it answers, every job read and
write goes through the six `ai_job_*` functions (versioned compare-and-swap, leases in `lease_expires_at`, one active job per
settings, idempotency key per admin). Instance files are used only if the functions are missing (`kind=file`, re-probed every
5 minutes) and never when the database is merely unreachable (the request fails instead). On Render the old job files lived in
`/tmp` and were discarded by the deploy; there is nothing to import.

H-1 (2026-12-12): implemented in PR #6 (branch `feat/h1-durable-operational-state`) with proposed migration 029 (not
applied, not deployed; runbook `docs/ai/H1_PRODUCTION_MIGRATION_AND_ROLLBACK_RUNBOOK.md`, which separates repository
implementation, migration readiness, deployment readiness and production completion). The final review's fixes changed
029's hashes: migration `ca6268298379e06f90b48181075355ba00d50bacefde472d97b91a04f0320286`, rollback
`81792ecc76a7add2dc46fb26fd35e590b00b43b00e90a52367a340042cf42bdd` (pinned in `backend/tools/prod_migrate.py`).
The pre-H-1 settings are carried over by capture (`tools/ai_settings_capture.py`) and an insert-only import after the
deploy. Until that release, the following is
not durable (still per instance, in `/tmp` on Render, reset by every deploy or restart): saved routing overrides and model
toggles, admin token budgets, the usage log and therefore the daily budget counters, the circuit breaker, and the model-health
monitor's state and history. Migration 027 covers generation jobs only. See `docs/ai/ARCHITECTURE.md`, "Deployment scope".

The sections below are the history of the release and are kept for the record; where they say 027 is pending, this table
supersedes them.

## 0. Production-only release attempt (2026-12-11): gate result STOP

The owner chose not to use a staging project and authorized read-only production audits, migration 027 after every gate passes,
and the PR #4 merge after that. Result: **the production safety gate did not pass; migration 027 was not applied and PR #4 was not
merged.**

| Gate | Status | Evidence |
|---|---|---|
| Production connection available | VERIFIED exists | `VOCABIST_PROD_DB_URL` is an environment secret of the protected GitHub environment `vocabist-production-db` (branch policy: `main` only; required reviewer: `vocabl`) |
| Read-only audit run | **PENDING owner approval** | run 48703085511 (`prod-db-migrations.yml`, stage `audit`, on `main` `936b6dd`) is waiting at the environment gate; the automation token gets HTTP 403 when approving, and the gate was not bypassed |
| Project identity | **UNVERIFIED** | needs that audit (or the new `ai-audit` stage, which prints a SHA-256 fingerprint of the project ref, never the ref or URL) |
| Migration history and schema drift | **UNVERIFIED** | the repository has no migration history table; the audit classifies 001-024 from the schema |
| Migration 027 absent, prerequisites | **UNVERIFIED** in production; verified in CI rehearsal | `ai-audit` CI rehearsal: table and functions absent, roles present, plpgsql present |
| Backup / PITR recoverability | **UNVERIFIABLE with the available access** | a database role cannot see Supabase backups or PITR; it needs the Supabase dashboard (Database > Backups) or a management-API token, neither of which is available. Per the owner's rule this alone stops migration 027 |
| Saved routing overrides | **UNVERIFIED** | stored in the instance's `config.json`, readable only through `GET /api/admin/ai/routing` with a production admin session (not available); the production API host is also not reachable from this sandbox |
| Render / Cloud Run instance limits | **UNVERIFIED** | no Render or Google Cloud access. Verified only: the latest Render deployment recorded on GitHub (environment `main - vocabist-api-staging`) is `936b6dd`, the current `main` |
| Migration 028 need | **NOT ESTABLISHED** | read-only audit tool ready (`ai-audit`), not run in production |

Added for the next attempt: `tools/prod_migrate.py ai-audit`, a read-only stage (session forced read-only and checked; prints counts
and booleans only: identity fingerprint, table count, word count, 027 objects present or absent, roles, plpgsql, the word-key repair
plan summary split by provenance and status, and the number of non-ASCII headwords). It is rehearsed in CI against PostgreSQL
(`postgres` job). Because the protected environment only admits `main`, it can run in production only after it reaches `main`.

What the owner can do to unblock (no credential needs to be shared):
1. Approve run 48703085511 in the Actions tab (read-only) and share the summary.
2. Confirm in the Supabase dashboard that daily backups and, ideally, PITR are enabled for the production project, with the
   latest restore point time.
3. Decide whether PR #4 may merge before migration 027 (it runs without 027: jobs use instance files). If yes, merge with
   `[skip render]`, then run `ai-audit`, then migration 027 through a reviewed addition to the production workflow.

Status: Phase 1 complete. Phase 2 (production migration, merge) was **not** performed. Nothing in production was changed.

## 0b. Release runbook (final state 2026-12-11)

Done on the PR branch: guarded production stages in `tools/prod_migrate.py` and `prod-db-migrations.yml`:

* `ai-audit` (read-only): forced and verified read-only session; prints the project fingerprint (first 12 hex digits of SHA-256 of
  the project ref), table and word counts, whether 027's objects exist and its prerequisites hold, and the 028 repair-plan summary
  by provenance and status. Never a row, word, host, ref or URL.
* `m027` (needs `confirm=apply-027` and `expect_fingerprint`): checks the migration and rollback files against pinned SHA-256
  (`cc5b17a0eb7a3d0e...`, `ca4ee06443137e35...`), runs `ai-audit`, refuses a different fingerprint, requires 001-024 classified A,
  refuses a partly present 027, applies 027 **once** in one transaction (a second run only verifies), verifies table, RLS without
  policies, 5 indexes, both named constraints, 6 `SECURITY INVOKER` functions, `service_role` SELECT/INSERT/UPDATE without DELETE and
  no client-role access, runs `migrations/verify/027_functional_check.sql` inside a transaction that ends in ROLLBACK (create,
  idempotency, one active job per settings, compare-and-swap lease claim, stale worker refused, RUNNING-needs-worker and count
  constraints, COMPLETED final, insert-only import) and checks no row is left, then compares the full schema fingerprint and the
  exact row count of every existing table before and after.
* Rehearsed in CI against PostgreSQL: refused without the confirm word, refused with a wrong fingerprint (nothing applied), applied
  once, verified, functional check rolled back with 0 rows left, no drift, second run "ALREADY APPLIED".

Not done, and why:
* **PR #4 is still a draft.** GitHub refuses to merge a draft (REST merge: HTTP 405), and the only API that converts a draft to
  ready is GraphQL, which this environment does not support. Pushing the branch to `main` directly would bypass the pull request and
  was not done. Owner action: click **Ready for review** on PR #4.
* **Migration 027 was not applied.** The protected environment admits `main` only, so the guarded stage exists in production only
  after the merge; every production run also needs the owner's approval at the environment gate (the automation token gets
  HTTP 403 when approving).

Remaining sequence (each step verified before the next):
1. Owner: mark PR #4 ready for review.
2. Merge PR #4 with a merge commit whose title contains `[skip render]`. Evidence that Render honours the marker on this service:
   six backend-changing commits on `main` carrying it (`1f04fa6`, `397ef73`, `677e34e`, `c69badb`, `6dddbdd`, `7f1eb32`) have no Render
   deployment record; every Render deployment record on GitHub corresponds to a manual deploy. `render.yaml` adds no synced values,
   so even a Blueprint-managed service would see no configuration change. The Supabase GitHub app has no `supabase/` directory to
   apply. Check `GET /repos/vocabl/Vocabist/deployments?environment=main - vocabist-api-staging` afterwards: no new record.
3. Run `prod-db-migrations.yml` on `main`, stage `ai-audit`; owner approves; read the fingerprint and the 027 and 028 results.
4. Run stage `m027`, `confirm=apply-027`, `expect_fingerprint=<from step 3>`; owner approves; read `M027_RESULT`.
5. Do not delete legacy job files. The deployed API keeps using files until a separately authorised deployment of `main`, after
   which `GET /api/admin/ai/jobs` reports `job_store: database`.

## 0a. Owner decisions and the approved production audit (run 48703085511)

Owner decisions (2026-12-11): use the existing production project; no staging project; stay on the Supabase Free plan, which
has **no scheduled backups and no PITR**; accept the additional recovery risk; apply 027 when the audit confirms it is safe; merge
PR #4; do not deploy.

Audit run 48703085511 (stage `audit`, `main` `936b6dd`, approved by the owner, completed successfully 2026-12-11T03:15Z). Verified
from its artifact (counts and names only; it prints no host, ref, URL or row content):

| Fact | Value |
|---|---|
| Session | `read_only_transaction = on`, not a replica, database `postgres`, role `postgres`, PostgreSQL 17.6 |
| Migration state (schema classifier, 001-024 and 020) | all 25 classified **A** (applied as reviewed); plan: nothing to apply, no stop |
| Data pre-checks | 0 duplicates, 0 invalid dates; 11 sessions, all hashed |
| Public tables | 28, every one with RLS on; no RLS policies; no client-role table privileges |
| Words | 1,001 rows |
| Migration 027 objects | **absent**: no `ai_generation_jobs` table, no `ai_job_*` function |
| Migration 028 objects | absent (`word_key_repairs`) |
| Outside the reviewed 001-024 set | `user_avatars` (proposed 025) is present: applied earlier by the owner, unrelated to 027 |
| Project fingerprint | not printed by this stage; the new `ai-audit` stage prints a SHA-256 fingerprint of the project ref |

Backups: **unavailable** under the current plan; no recoverable Supabase backup or PITR exists and none is claimed. An independent
logical dump was considered and **not taken**: a data dump contains account data (emails, password hashes, sessions) and would need
an owner-held encryption key and a private store, neither of which exists in this environment; an unencrypted dump in a workflow
artifact would expose that data. What reduces the risk instead: 027 is additive (one new table and six new functions, no existing
row or object touched), it runs in one transaction (all or nothing), the guarded stage compares the full schema fingerprint and the
exact row count of every existing table before and after, and the reviewed rollback removes only 027's own objects and keeps any job
rows. The owner accepts the remaining risk.

## 1. Three decisions

| Decision | Verdict | Why |
|---|---|---|
| PR #4 **code** readiness | **READY, with conditions** | No open critical or high defect. All CI checks green on the final head (section 9). Conditions: single-instance deployment (section 4), check saved overrides (section 7), and merge with `[skip render]` so the merge does not auto-deploy. |
| PR #4 **merge authorization** | **NOT GRANTED / not performed** | A separate decision. The owner's merge precondition is a successful production migration 027, which is blocked (below). |
| Migration **027** production readiness | **NO-GO** | Passed local and CI PostgreSQL validation. It has **no real Supabase staging validation**. Production project identity, migration history and backup recovery are **unverified**. It stays NO-GO until all of those pass. |
| Migration **028** production applicability | **NOT REQUIRED (not applied)** | No affected records are established. Unless a read-only production audit (`tools/word_key_repair.py audit`) identifies affected records. See section 6. |

Missing production access is not treated as a reason to guess: no production credential was requested, read or used.

## 2. PR review and fixed defects

Scope: the full diff against `main` (143 files), read by area, plus the test suite and two live provider campaigns. Not done: mobile emulator or device testing, a staging deployment, anything against a real Supabase project.

| Severity | Finding | State |
|---|---|---|
| Critical | none | n/a |
| High | Budgets, breaker, usage, saved overrides, monitor state and (without 027) job files are per instance while `deploy.ps1` allowed 5 instances | **Mitigated in code and configuration** (section 4); distributed consistency is not implemented and not claimed |
| High | Saved admin overrides beat new defaults | **Documented** (`docs/ai/TASK_ROUTING.md`); both admin UIs label "Custom"; production overrides **UNVERIFIED** (section 7) |
| Medium | Half-open circuit-breaker probe slot could stick forever | Fixed, tested |
| Medium | Web Platform health page compared lower-case statuses | Fixed, tested |
| Medium | A Phase 1 harness test passed only through another test's leftover state | Fixed |
| Medium | Benchmark hooks stacked on a second run | Fixed |
| Medium | Monitor scheduler could start on a multi-instance or scale-to-zero topology | Fixed (section 4) |
| Medium (open) | Without 027, generation jobs are instance-local files and do not survive a redeploy on an ephemeral disk | Open by design until 027 is applied |
| Low | Monitor history is file based and per instance | Documented |

Areas reviewed: gateway, fallback and `Retry-After`, budgets and usage accounting, registry (18 records: 7 active, 6 experimental, 5 retired), routing, vocabulary generation (insert-only, REVIEW and AI_GENERATED), job recovery and idempotency, authentication and authorization (every AI admin route depends on `get_current_admin`; the new monitor routes are tested for 401 and 403, unknown fields, rate limits and audit logging), Unicode keys, Supabase compatibility, Mongo and Emergent exclusion, CI workflows, and both admin UIs.

## 3. Cloudflare POC (`cloudflare-poc/`): EXPERIMENTAL, UNSUPPORTED

It is a December 2026 proof of concept of the API on Cloudflare Workers (Python). It is not deployed and nothing here migrates production to it. It contains a **stale vendored snapshot** of the backend (for example `ai/registry.py` is 282 lines against 521 in `backend/`) taken before Phase 2, including `db/mongo_repo.py` and `db/dual_write_repo.py`, plus vendored third-party packages and a wheel cache (2,540 tracked files).

| Capability | Assessment |
|---|---|
| Provider gateway | Pre-Phase 2 copy: no circuit breaker, no jittered backoff, no Retry-After policy, no usage v2, no dimension guard. **Unsupported** |
| Model registry | Old registry without the Phase 2 metadata, Inkling 2 Mini or the experimental records. **Unsupported** |
| Budgets, circuit breaker, usage | Per-isolate memory and files; a Worker has no durable local disk. **Unsupported** |
| Monitoring | No scheduler, no cron or Durable Object design. **Unsupported** |
| Generation jobs | `results/G.json`: a `create_task` background task stayed `started` and never completed; only `wait_until` I/O finished. Long jobs **do not work** |
| Supabase | Read access worked in the POC (`results/B.json`: 855 words, 2048-dimension vectors). **Experimental** |
| Speech | `results/TTS.json`: `grpc` is not importable, so Magpie TTS fails. **Unsupported** |
| Authentication, bcrypt, NVIDIA embeddings | Worked in the POC (`results/C`, `D`, `E`); measured, not production-qualified |

Verdict: any use needs a fresh port of the current backend and a design for shared state; none of that exists. The only repository note on it is in this document and in the earlier Phase 9 audit.

## 4. Deployment topology (supported configurations)

**Maximum supported backend instances: 1.** What is per instance: circuit breaker (memory), token budgets and counters, usage log, model status, saved routing and budget overrides (`config.json`), monitor state and history, and generation job files until 027.

What the code now enforces (`backend/ai/deployment.py`, tested in `tests/test_ai_deployment.py`, mocked environment variables, including tests that read the actual `render.yaml` and `deploy.ps1`):

| Topology | Result |
|---|---|
| Render (`render.yaml` declares `VOCABIST_MAX_INSTANCES=1`, `VOCABIST_MIN_INSTANCES=1`) | single always-on instance: scheduler allowed (needs `AI_MONITOR_SCHEDULER=1`) |
| Cloud Run via `deploy.ps1` defaults (min 0, max 1; the script writes both values into the service environment) | single instance that can scale to zero: API supported; **scheduler refused** (scale to zero) |
| Cloud Run with `-MinInstances 1 -MaxInstances 1` | scheduler allowed |
| Cloud Run with `-MaxInstances` above 1 | the script **refuses** unless `-AcceptPerInstanceState`; even then the **scheduler refuses to start** and the log, `/ai/health`, `/ai/budgets` and the monitor panel say why |
| Cloud Run with undeclared or unparseable limits | topology unknown: **scheduler refused**, warning logged |
| `AI_REQUIRE_SINGLE_INSTANCE=1` | a non-single or unknown declared topology is a **startup error** |

Limits of this protection, stated plainly: a process cannot see the real instance count, so the check validates what the deployment declares; a file lock only stops two workers sharing one disk and is not a distributed lock; the check does not make budgets or overrides consistent across instances. Scale to zero also drops the instance's state directory.

Production today (unverified, not inspected): the Cloud Run service may still be running with the old `--max-instances 5` from an earlier deploy. Nothing was redeployed. Until it is redeployed with the new script (or limits are set by the owner) the service has no `VOCABIST_*_INSTANCES` variables, the topology reads as "unknown" on Cloud Run, and the scheduler would refuse to start (the safe default). No environment variable was changed.

## 5. Monitoring readiness

Verified by tests (all mocked provider; no real emulator or device was used for the mobile screen):

| Requirement | Evidence |
|---|---|
| Intervals 30, 60, 300 s; default 60 s | `resolved_settings`, `update_settings` tests |
| At most 3 models at 30 s | refusal of the fourth |
| No duplicate or overlapping checks | in-flight set; `AlreadyRunning`; HTTP 409 test |
| Manual rate limits | 5 s per model, 20 per minute, HTTP 429 with `Retry-After` |
| `Retry-After`, jitter, backoff | `next_delay` bounds; 429 sets the next due time |
| Transitions and recovery | one transient failure is DEGRADED, three are UNAVAILABLE, 429, auth, configuration and 404/410 decide at once, recovery needs two consecutive successes (also after a flaky interruption) |
| Daily monitoring budget (300,000 tokens), exhaustion pauses without marking unhealthy | `test_budget_spent_pauses...` |
| Monitoring usage separate from normal usage | `usage.aggregate` excludes `model_health_check` and reports `monitoring` |
| Retention 7 days and 1,000 records per model | `test_history_retention_by_age_and_count` |
| Authentication and sanitization | 401 and 403 on every endpoint; keys and key-shaped text removed from errors and responses |
| Cannot modify vocabulary, generation jobs, routing or model state | static source test plus a test that probes never change routing or the breaker |
| Scheduler refuses unsupported topologies | section 4 tests |
| Web and mobile UI | component and unit tests only; mobile device or emulator testing was **not** run |

The probe proves a 24-token request was answered, not that a long vocabulary prompt will succeed.

## 6. Migrations

### 027 (`backend/migrations/proposed/027_ai_generation_jobs.sql`): NO-GO for production

Reviewed in full: table with status, count and "running has a worker" constraints, a unique index for one active job per settings and one for (admin, idempotency key), a lease index; RLS enabled with no policies; six `SECURITY INVOKER` functions with a fixed `search_path`; privileges revoked from `PUBLIC`, `anon` and `authenticated`, `SELECT, INSERT, UPDATE` (no `DELETE`) and `EXECUTE` to `service_role`; versioned compare-and-swap that never changes a COMPLETED or CANCELLED job's status; additive and idempotent; rollback file keeps rows in a renamed table.

Validated: **local and CI PostgreSQL only** (`tests/test_pg_generation_jobs.py`, `test_generation_durability.py`: two-process lease claims, lost-update checks, idempotency, rollback; CI `postgres` job green). **Not validated: a real Supabase staging project**, because none exists in this repository or its workflows and no staging credential is available. **Unverified: production project identity, applied migration history, and backup or point-in-time-recovery readiness.** Dependents of 027: only the job store (`generation_job_store.PostgresJobBackend`, `db/supabase_repo.ai_job_*`, `ai/jobs.get_store`, the legacy import endpoint); the backend falls back to job files without it. PR #4 does not need it to run.

Procedure (for the owner, after staging passes). The repository's established path is the protected workflow `.github/workflows/prod-db-migrations.yml` with the `VOCABIST_PROD_DB_URL` environment secret; 027 is deliberately outside its reviewed hash list (`tools/prod_migrate.py`), so adopting it means a reviewed change to that list.
1. Create an isolated Supabase staging project; apply migrations 001 to 024 and 027; run `tests/test_pg_generation_jobs.py` against it; run the backend with `DB_BACKEND=supabase` and `AI_JOB_STORE=database` and create, claim, interrupt and resume a job.
2. In production: confirm the project reference and the applied-migration list; confirm a recent backup or PITR; confirm 027 is absent.
3. Apply 027 once, in one transaction (SQL editor or the reviewed workflow). Verify the table, indexes, six functions, RLS and grants; check `GET /api/admin/ai/jobs` reports `job_store: database`.
4. Import legacy job files with `POST /api/admin/ai/jobs/import-legacy` (dry run first); never delete the files.
Rollback: `proposed/027_ai_generation_jobs_rollback.sql` (drops the functions, renames the table, keeps every row); the API falls back to files by itself. Restore from backup or PITR only if a data fault, not a feature fault, occurs.

### 028 (`backend/migrations/proposed/028_word_key_repairs.sql`): NOT APPLICABLE

It adds a backup table used only by `tools/word_key_repair.py`. The bug it repairs (non-ASCII letters dropped from stored headwords and keys before the Unicode fix) cannot have damaged the curated library: **0 of the 271 curated headwords in the repository contain a non-ASCII character**. Production AI-generated or imported words are unknown. The tool's `audit` is read-only, proposes only evidence-based repairs, lists conflicts without applying them, and applies in one transaction with a backup, but production use also needs `--production --backup-verified` and owner approval. Apply 028 only if a read-only production audit identifies affected records, with the repair scope approved explicitly. Otherwise leave it unapplied.

## 6a. What was not verified

Real Supabase behaviour; production schema and migration state; backups; saved overrides in production; mobile on a device or emulator; live 429 behaviour from NVIDIA (none occurred in the 853 re-benchmark calls or the 604 Phase 1 calls); behaviour under more than one backend instance.

## 7. Routing: current versus recommended

**Current** = `DEFAULT_ROUTING` in `backend/ai/router.py` on this branch (and the code default on `main` is the older chain). **Saved production overrides: UNVERIFIED**: reading them needs `GET /api/admin/ai/routing` with a production admin session, which is not available. Where an override exists it wins, and the column "saved override" cannot be filled in.

| Task | Current default chain (primary first) | Required capability | Saved production override | Recommended (not applied) |
|---|---|---|---|---|
| vocabulary_generation | super-vl, bolt, inkling-2-mini, lightning | chat | UNVERIFIED | inkling-2-mini, super-vl, bolt, lightning |
| vocabulary_enrichment | bolt, super-vl, lightning | chat | UNVERIFIED | unchanged |
| advanced_vocabulary_analysis | super-vl, bolt | chat | UNVERIFIED | unchanged |
| practice_generation | super-vl, bolt, lightning | chat | UNVERIFIED | unchanged |
| classification | bolt, lightning | chat | UNVERIFIED | unchanged |
| semantic_embedding | nemotron-embed-v2 (Embed 1B, 2048-d) | embedding | UNVERIFIED | unchanged (Embed 8B blocked: 4096-d) |
| translation | riva-translate, super-vl, bolt | translation | UNVERIFIED | unchanged |
| multimodal_learning | super-vl | vision | UNVERIFIED | unchanged (no fallback by design) |
| long_document_analysis | super-vl, lightning | chat | UNVERIFIED | unchanged |
| advanced_agentic_task | super-vl, bolt | chat | UNVERIFIED | unchanged |
| ai_coach_advanced | super-vl, lightning | chat | UNVERIFIED | unchanged |
| ai_coach | super-vl, lightning, bolt | chat | UNVERIFIED | unchanged |
| speech_synthesis | magpie-tts | speech | UNVERIFIED | unchanged |
| content_review | super-vl, lightning, bolt | chat | UNVERIFIED | unchanged |

Compatibility: every default model exists in the registry, is enabled, non-retired and has the required capability (enforced by `validate_chain` and the registry tests). Experimental, disabled models outside every chain: Ultra (`nemotron-ultra`), Nano Omni, Embed 8B (blocked), rerankers, content safety. **Ultra stays experimental**; the owner may enable it per bulk job in the admin panel. Only `vocabulary_generation` has benchmark evidence for a change; the others are not re-measured here. The recommendation moves Inkling 2 Mini from third to first, keeps Super VL second for its speed and adds no production change. It rests on three fixtures of one provider and one date, and is the owner's decision to apply.

## 8. Benchmark: three independent fixtures

Same harness, scorer and judge scheme throughout; each model pinned with its registry request parameters through the real gateway; the 100-word runs use the real generation engine on an in-memory copy of the curated library. Fixture 1 is the Phase 1 plan (run 48679888987), fixtures 2 and 3 use 30 different (CEFR, exam, part of speech) configurations each and a different engine target (B2 TOEFL verbs, C1 GRE adjectives; run 48688343403). Artifacts: `backend/benchmarks/phase2/rebench/`, `rebench_fixtures/`, `rebench_aggregate.json` (reproduced by `tools/ai_rebench_aggregate.py`, checked by a test). 853 provider calls in total across the three fixtures.

| Model | Score per fixture (mean) | Genuinely new words (of 900) | Valid JSON samples (of 90) | Median sample latency per fixture | Worst p95 | Tokens per new word | 100-word runs completed (failed batches) |
|---|---|---|---|---|---|---|---|
| Nemotron 3 Ultra | 94.9, 94.1, 92.0 (93.7) | 636 (70.7%) | 90 (100%) | 16.8, 13.0, 18.5 s | 46.7 s | 195 | 3 of 3 (0) |
| Inkling 2 Mini | 94.2, 93.1, 93.0 (93.4) | 669 (74.3%) | 90 (100%) | 10.5, 8.2, 9.1 s | 20.4 s | 398 | 3 of 3 (2) |
| Bolt | 87.9, 86.8, 86.7 (87.1) | 459 (51.0%) | 90 (100%) | 7.8, 8.2, 8.9 s | 12.8 s | 198 | 0 of 3 (stopped at 49, 24, 20: saturated) |
| Super VL | 85.7, 85.5, 86.1 (85.8) | 539 (59.9%) | 75 (83.3%) | 6.6, 5.7, 5.9 s | 9.6 s | 244 | 2 of 3 (14 failed batches; 47 of 100 in fixture 3) |
| Lightning | 71.3, 70.6, 70.3 (70.7) | 411 (45.7%) | 54 (60.0%) | 7.2, 6.7, 7.3 s | 11.0 s | 271 | 0 of 3 (31, 61, 59; provider unavailable, 32 failed batches) |

Reliability: HTTP-level, 0 timeouts and 0 HTTP 429 in every model across all three fixtures. Ultra had 1 HTTP 502 (fixture 2, retried successfully). Failures for Super VL and Lightning were malformed or unusable output, not transport errors. Rankings were stable across fixtures: Ultra and Inkling lead by 6 points, Bolt and Super VL follow, Lightning is last. Word-set overlap between a configuration and its repeat was 0.06 to 0.52 (outputs vary run to run).

Engine integrity in all 20 single-model and chain runs: 0 curated words changed, every new word REVIEW and AI_GENERATED, the engine's valid count equal to the new words in the repository, duplicates not counted. Nothing was written to any database.

**Ultra, 100-word reliability.** Pinned: 3 of 3 completed with 0 failed batches (and 0 retries). Through the engine with the fallback chain (Ultra first): 2 of 4 completed; the others stopped as "saturated" at 60, 67 and 70 words (many in-job duplicates), not because of failures. The pattern is Ultra repeating its own words once a narrow level and part of speech is exhausted. Criteria for a recommendation to promote Ultra were: valid JSON at least 97% (met: 100%), 100-word completion on every fixture (met pinned, not met through chains: 5 of 7 runs), p95 inside its 150 s timeout (met: 46.7 s), no unexplained failures (met), and evidence under rate limiting and sustained load (**not met**: no 429 ever observed, no soak). **Ultra is therefore not called production-validated; it stays experimental** and is a candidate for an owner-enabled offline bulk tier.

**Live fallback and circuit breaker** (fixtures 2 and 3, chain `kimi-k3` (retired, HTTP 410) then Ultra then Super VL): 13 calls to the retired model all failed with HTTP 410 and cost 0 tokens; every batch was then served by Ultra with 0 failed batches; both runs ended with the breaker for `kimi-k3` open (`open`, opened 3 times in fixture 2 and 2 times in fixture 3, probing again after each cooldown, so the dead model took 7 and 6 calls instead of one per batch). Fixture 3 completed 100 of 100; fixture 2 reached 70 (saturated).

**Simulated 429** (mocked, `test_simulated_429_is_recovered_by_the_real_engine_and_gateway`): three 429 answers with `Retry-After`, then success; the real gateway retried and the engine finished with REVIEW words. No live 429 was produced because that would require exceeding the key's rate limit deliberately.

## 9. Tests and CI (final head)

GitHub Actions on the branch head (counts from the CI logs; the final docs-only commit was re-run, see the delivery message).

| Suite | Result | Kind |
|---|---|---|
| Backend `test` job (pytest) | 1,445 passed, 0 failed, 0 skipped | mocked provider tests (fake NVIDIA, fake clock, in-memory repositories); no live call |
| Backend `postgres` job | 159 passed, 2 deselected, then 2 passed, 8 deselected; 0 failed | **local PostgreSQL** in CI (includes migration 027 and 028 tests) |
| Backend `e2e-api` job | base 101 passed 0 failed; nvidia 17 passed 0 failed; 24 passed 0 failed | real API against a throwaway PostgreSQL stack |
| `docker`, `powershell-5-1` jobs | success | container build and startup checks; script parse and refusal checks |
| Frontend (mobile app) | 374 node tests passed, 0 failed, 0 skipped; `tsc --noEmit` and `eslint .` clean | unit tests; **no emulator or device** |
| Admin web | 25 node tests passed, 0 failed; 34 vitest tests passed (5 files); lint with `--max-warnings 0`, `tsc` and `next build` succeed | component tests; no browser device matrix |
| Dependency audit | production: 0 vulnerabilities (admin web); Python: none known; 3 moderate transitive findings in the mobile app's `react-native-svg` chain, unchanged by this branch and below the workflow's failure threshold | |
| Secret scan (Gitleaks) | success | |

Live provider tests (real NVIDIA, CI secret `NVIDIA_API_KEY`): smoke run 48634152347 (12 checks, 10 calls), re-benchmark run 48679888987 (271 calls), fixtures run 48688343403 (582 calls). Real Supabase staging tests: **none** (no staging project exists).

## 10. Required configuration (unchanged by this work)

`DB_BACKEND=supabase`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `NVIDIA_API_KEY`, `ADMIN_EMAILS`; never `VOCABIST_ALLOW_LEGACY_DB`. New and optional: `VOCABIST_MAX_INSTANCES`, `VOCABIST_MIN_INSTANCES` (set by `deploy.ps1` and `render.yaml`), `AI_REQUIRE_SINGLE_INSTANCE`, `AI_MONITOR_SCHEDULER` and the `AI_MONITOR_*` variables (`docs/ai/ENVIRONMENT.md`). Deployment of this branch is a separate, explicit owner step; a merge to `main` auto-deploys Render unless the merge message contains `[skip render]`.

## 11. Final AI platform configuration (recommendation, nothing applied)

Primary vocabulary generation: Inkling 2 Mini (`reasoning_effort=low`, 6,000-token floor, JSON mode) or, without a routing change, Super VL as today. Fallbacks: Super VL, Bolt, Lightning last. **Experimental**: Ultra (offline bulk, admin-enabled), Nano Omni, Embed 8B (blocked), rerankers, content safety. Translation: Riva then Super VL then Bolt. Embeddings: Embed 1B v2 (2048-d), no fallback. Reranking: none routed. Speech: Magpie. Vision: Super VL. Budgets: per task as set by an admin; monitoring 300,000 tokens per day. Monitoring: 60 s default, 30 s for at most 3 selected models, 300 s for optional models. Backend instances: 1; scheduler only on a single always-on instance with `AI_MONITOR_SCHEDULER=1`.
