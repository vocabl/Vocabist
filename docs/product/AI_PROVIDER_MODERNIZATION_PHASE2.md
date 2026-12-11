# AI provider and model registry modernization: Phase 2 implementation report

Branch `feature/ai-provider-modernization-phase2` (base: `audit/ai-model-benchmark-phase1`, which contains
`fix/vocabulary-generation-target`). **Not merged, not deployed.** Production routing, environment variables, data,
migrations and vocabulary were not touched. The Phase 1 report (`AI_MODEL_AUDIT_PHASE1.md`) is preserved and extended with
the closure section; the reference documentation is in `docs/ai/`.

## 1. Baseline (inspected before changing anything)

| Item | Finding |
|---|---|
| `main` | `936b6dd`, no AI changes since; CI green |
| `fix/vocabulary-generation-target` | `89aac09`, 5 commits ahead of main, unmerged, CI green; contains the target-driven engine, durable job store (proposed migration 027), word-key repair (028) |
| `audit/ai-model-benchmark-phase1` | stacked on the fix branch; Phase 1 harness, two live runs, closure runs |
| gateway before | retry once on 429/5xx/connection, fallback on timeout/404/malformed, Retry-After honoured to 5 s, rate-limit provider skip, per-call usage in jobs; but no circuit breaker, no budget, no jitter, usage events without status/served model/estimated flag, model facts spread across code, a Nemotron-only prompt sent to every model with the `reasoning` capability |
| database selection | `DB_BACKEND` unset fell back to MongoDB; `motor` and `pymongo` in the production image |

Ancestry was checked (`git merge-base --is-ancestor`): `89aac09`, `31efcdf`, `0bc4051` and `d379a9a` are all ancestors of the Phase 2
head. The Phase 2 branch was created from the audit branch (no rebase, no force-push); the later closure commits were merged
with `--no-ff`.

## 2. Phase 1 closure (prerequisite)

Reported in `AI_MODEL_AUDIT_PHASE1.md`, section "Phase 1 closure". In short, from 76 targeted live calls (runs 48623499103 and
48628250880): Inkling 2 Mini was failing because of the request, not the model (default effort used the whole output budget on
reasoning; with `reasoning_effort=low` and a 6,000-token floor it was valid on 12 of 12 calls); Step 5 Preview, Inkling 2 Small,
GLM-5.3-Flash and MiniMax answer only after 54 to 142 s; Kimi K3.1 Pro returns HTTP 503 Overloaded; GLiNER2 PII and Nemotron Parse are
unverified and Transcribe is not hosted. The benchmark latency defect (limiter wait inside timers) is fixed, tested, and the corrected
figures are derived from the original call log.

## 3. What was built

### Registry (`ai/registry.py`, `ai/benchmark_summary.*`)
One record per model with family, lifecycle, endpoint and API type, capabilities, request settings, output floor, timeout, embedding
dimensions, rate-limit information, fallback eligibility and benchmark evidence (score, date, latency, reliability). 18 records; all 11
previous keys and provider ids unchanged (a test pins them). Facts are only set when verified. Evidence is generated from the committed
artifacts and checked by tests. Six experimental records (hosted endpoint verified, off, unrouted); Nemotron Parse, Transcribe, GLiNER2
not registered. Details: `docs/ai/MODEL_REGISTRY.md`.

### Gateway (`ai/gateway.py`, `ai/health.py`, `ai/policy.py`, `ai/budget.py`, `ai/providers/`)
Circuit breaker that never removes the last way to serve a request; bounded, jittered backoff with `Retry-After` as a floor; a policy table
with a row per task; daily token budgets that stop before any provider call; served model, HTTP status, retries and rate-limit flag on every
usage event; reported and estimated tokens kept apart; embedding width guard; a `rerank` provider method and `run_rerank` (named model, no
route); fallbacks logged and returned; provider error bodies scrubbed of key-shaped text. The Nemotron "detailed thinking off" prompt is now an
explicit per-model flag. The provider interface stays one adapter (NVIDIA); specialist endpoints are separate methods. Details:
`docs/ai/ARCHITECTURE.md`, `docs/ai/USAGE_AND_LIMITS.md`.

### Routing (`ai/router.py`)
Defaults follow the evidence; overrides are validated when written. Vocabulary generation: Super VL, Bolt, Inkling 2 Mini, Lightning.
Translation (Riva), embeddings (Embed 1B), TTS (Magpie), vision (Super VL) unchanged. Table and reasons: `docs/ai/TASK_ROUTING.md`,
`docs/ai/MODEL_SELECTION.md`.

### Vocabulary generation (protected)
The engine was **not redesigned**. Two minimal changes, both tested: `token_budget_exhausted` is a fatal code (a spent budget stops the job
with its progress saved instead of retrying), and generation results also return the served model id. The engine's insert-only writes,
duplicate and morphology checks, Unicode keys, idempotency, leases, recovery, cancellation, REVIEW status and token accounting are
untouched; its existing suites (`test_vocab_generation.py`, `test_generation_durability.py`, `test_pg_generation_jobs.py`) pass in the same CI runs.

### Admin
Backend: `/ai/benchmark`, `/ai/health`, `/ai/budgets`; richer `/ai/providers`, `/ai/models`, `/ai/routing`, `/ai/usage` (all additive; a test
checks every pre-existing field is still there). Mobile admin: models, routing (editable, confirmed, validated), usage with budgets (editable),
providers and health, a Benchmark screen. Web admin: an **AI platform** page (five tabs, read-only). No third admin app. Guide: `docs/ai/ADMIN_GUIDE.md`.

### Database
`get_db()` has no default: an unset `DB_BACKEND` fails at startup with an explicit message; `mongo`/`dual` need `VOCABIST_ALLOW_LEGACY_DB=1`;
`motor`/`pymongo` moved to `requirements-legacy-mongo.txt` and are installed in the image only with `--build-arg WITH_LEGACY_MONGO=1`.
The legacy repositories, migration scripts, rollback history and their tests are kept. No Emergent reference remains in runtime code (tested).

### Documentation
`docs/ai/`: ARCHITECTURE (provider architecture and fallback architecture), MODEL_REGISTRY, TASK_ROUTING, USAGE_AND_LIMITS (token usage and
rate-limit policy), ADMIN_GUIDE, ENVIRONMENT, OPERATIONS (model retirement, provider onboarding, rollback), EMBEDDING_STRATEGY, MODEL_SELECTION.

## 4. Decisions and evidence

| Decision | Evidence |
|---|---|
| Super VL first for bulk generation | stage 1 97.8, engine run 100 / 100 (the only model to finish), 26 of 30 valid calls at stage 2 |
| Bolt second | stage 1 92.9, 12/12 and 30/30 valid calls, 7 s median; saturates at 64 / 100 in the engine run |
| Inkling 2 Mini third | closure run: 12 / 12 valid, 104 / 120 new unique, 13 s median; no 30-sample or engine run; about 2x tokens per new word |
| Lightning demoted to last | 6 of 12 valid calls, engine run 45 / 100 and `provider_unavailable`; kept as a last resort rather than removed |
| Ultra registered inactive | best quality (91.7) but 26 to 31 s per call; for offline jobs an admin can enable |
| Riva kept | chrF 91.5 vs 92.5 vs 95.1 on one reference: not enough to replace the baseline |
| Embed 8B blocked, 1B kept | 4096 dimensions vs `vector(2048)`; no safe migration exists yet |
| Reranking, Parse, ASR, PII, content safety not wired | no Vocabist workflow needs them / endpoints unverified (see `MODEL_SELECTION.md`) |
| No new migration | nothing in Phase 2 needed schema (embedding options are documented, not built) |

## 5. Tests and checks (what each one actually is)

| Check | Result | Kind |
|---|---|---|
| Backend suite (CI run 48635025651, job `test`) | **1,359 passed** | in-process tests with fake providers and an in-memory repository: **mocked** |
| `postgres` job | passed | **real PostgreSQL** (throwaway container): the existing migration, RLS, permission and durable-job (`test_pg_generation_jobs.py`) suites |
| `e2e-api` job | passed | **real API** against throwaway PostgreSQL + PostgREST with a **local NVIDIA stub** (no real provider) |
| `docker` job | passed | **real container**: legacy image against a MongoDB container; the **production image has no `motor`/`pymongo` and exits with `DB_BACKEND is not set` / `legacy backend`** |
| New backend test files | in the run above | mocked: `test_ai_registry_phase2.py` (24 test functions), `test_ai_gateway_phase2.py` (42), `test_ai_admin_phase2.py` (17), `test_db_backend_selection.py` (12, several parametrised) |
| Frontend (run 48635032258) | 372 Node tests, full TypeScript check, lint, Expo SDK compatibility: **passed** | unit tests of pure helpers plus source assertions; screens are **type-checked and linted but not rendered** (the repo has no React Native render tests) |
| Admin web (run 48635038882) | 25 unit + 26 UI tests, lint, type check, production build, built-server smoke test: **passed** | UI tests render the new page against a mocked fetch |
| Live gateway smoke test (run 48634152347) | **12 of 12 checks passed, 10 real calls** | **real integration** (below) |
| Phase 1 closure runs (48623499103, 48628250880) | 76 real calls | **real integration** |
| Gitleaks, pre-commit checker, secret scan | passed on the final push | one reviewed false positive recorded in `.gitleaksignore` (a synthetic URL in an earlier commit of a test; the current tree builds it at run time) |
| `pip-audit` (production requirements, now without MongoDB drivers) and `npm audit` (dependency-audit workflow, run 48635044738) | no known vulnerabilities | real scan |
| Android emulator smoke, device testing, EAS build | **not run** | not run |

### Live integration (smoke test, run 48634152347, 2026-12-10)
All against the real NVIDIA endpoints with the registry as shipped: exact pinning of Super VL, Bolt and Inkling 2 Mini (Inkling with
`reasoning_effort=low` and the 6,000-token floor) each returned valid structured vocabulary from the requested model; default routing served by
Super VL without fallback; **a real fallback** (a non-existent model, HTTP 404) fell through to Bolt, with the failed attempt (`model_unavailable`,
HTTP 404) and the fallback served event recorded; Riva returned French; embeddings returned two 2048-dimension vectors from the active identity;
Magpie returned a valid 2.6 s WAV; coach JSON parsed; usage events carried HTTP status, served model and provider-reported tokens
(2,823 reported, 0 estimated); no key or prompt text in the usage log. Observed: Bolt returned 1 of 3 requested entries once (the engine tolerates
short batches).

## 6. Migrations

None created, none applied. Migration 027 (durable jobs) and 028 (word-key repair backups) remain proposed and **unapplied**; their PostgreSQL tests
run in CI against a throwaway database only. Embedding re-embedding options and rollback: `docs/ai/EMBEDDING_STRATEGY.md`.

## 7. Security review

API key: environment only, `Authorization` header or gRPC metadata only, never in a response, usage event, log, error or the frontend bundle
(tests: admin responses, usage log, error details, log-call static scan, redaction, bundle source scan). Routing and budget writes are admin-only
(401/403 tests), validated (task and model identifiers by pattern, chain rules) and logged with the admin id. The web admin proxy still forwards
only `/api/admin/*`; its AI page issues GET requests only. A model with a routing blocker cannot be enabled or routed. The dependency surface
shrank (no MongoDB driver in production). Request-size and rate limits on the API are unchanged.

## 8. Known limitations and open risks

1. Usage, budgets and circuit state are per instance (files and memory), as before; a redeploy on Render's ephemeral disk resets usage history.
   Moving usage to PostgreSQL would be a separate, authorised migration.
2. Inkling 2 Mini has 12 measured samples (no LLM judge, no stage 2, no engine run); its place in the chain is conservative (third).
   `reasoning_effort` is documented by the model's vendor and accepted by NVIDIA's endpoint on every call, but NVIDIA's own reference page could not be read.
3. All benchmark figures come from one day and one key; NVIDIA publishes no per-model limits. Phase 1 saw no 429 in 604 calls and one model returning 503.
4. A persisted admin override on the production instance beats the new defaults; after a future deployment, check the Routing screen for "custom override".
5. Mobile admin screens are type-checked and linted, with their logic unit-tested, but were not run on a device or emulator.
6. `maintenance.py`, `migrations/*` and `content_report.py` (legacy migration and reporting tools) need `VOCABIST_ALLOW_LEGACY_DB=1` and the legacy
   requirements; they were not run. `cloudflare-poc/` holds its own vendored copy of the backend and was not updated.
7. Observed, not changed: the web admin Platform health page compares model status in lower case (`healthy`, `available`) while the backend sends
   `AVAILABLE`, so it shows available models as a problem. The new AI platform page handles it correctly.
8. Parse, GLiNER2, Transcribe remain unresolved (formats or hosting unverified).

## 9. Deployment instructions (for a later, separately authorised step)

1. Review the pull request. Nothing here deploys itself: `render.yaml` deploys only from `main`, and this branch is not merged.
2. Before merging, confirm the Render service has `DB_BACKEND=supabase` (it does per `render.yaml`) and does **not** set `VOCABIST_ALLOW_LEGACY_DB`;
   otherwise the new build refuses to start (by design).
3. After deploy: run the `AI gateway smoke test` workflow (push `backend/benchmarks/phase2/RUN_SMOKE` or dispatch it); open Admin > Task Routing and
   look for "custom override" on tasks; open Providers & Models and check the lifecycle and benchmark lines; optionally set daily budgets.
4. Do **not** apply migrations 027 or 028 as part of this change; they have their own runbooks.

## 10. Rollback

Per change in `docs/ai/OPERATIONS.md`. For the whole branch after a future deploy: redeploy the previous image; the state store gains only optional keys
(`budgets`), usage events gain fields older code ignores, and no database schema changed. In production-facing terms the only behaviour changes are the
default chains (overridable per task) and the startup refusal without `DB_BACKEND=supabase`.

## 11. Production-readiness assessment

**Ready for review; not ready to deploy without the steps above.** Code, tests, live smoke test, security checks and documentation are complete for the scope.
What stands between this branch and production is a human decision: review of the default-chain change, the Inkling 2 Mini addition (small evidence base),
the stricter database startup check, and a staged rollout with the smoke test. Nothing in production was changed to reach this state.


## 12. Follow-up on PR #4: monitor and Ultra re-benchmark

* **Model health monitor** (`ai/monitor.py`, `docs/ai/MONITORING.md`): minimal inference probes, seven statuses, 30/60/300 s
  intervals, own token budget, file history with retention, admin API, web tab and mobile screen. Scheduler only with
  `AI_MONITOR_SCHEDULER=1` on exactly one instance. No migration.
* **Ultra re-benchmark** (`docs/ai/MODEL_SELECTION.md`, `backend/benchmarks/phase2/rebench/`): Ultra 94.9 and Inkling 2 Mini 94.2 lead
  Bolt 87.9 and Super VL 85.7 on 30 samples in one run; Ultra completed one of two 100-word engine runs. Ultra stays experimental
  and disabled; routing unchanged.
* Review fixes: circuit-breaker half-open slot could stick; the web Platform health page compared lower-case statuses; a Phase 1
  harness test passed only through state left by other tests. See `PR4_FINAL_REVIEW.md`.
