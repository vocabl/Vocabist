# Vocabulary generation: controlled validation of PR #13

Status: complete. PR #13 (`fix/vocab-generation-regression`) is still a draft: not merged, not deployed. Raw
results are in `backend/benchmarks/vocab_generation/results/`.

> **Later change (same PR).** This validation ran with the route of that time, Super VL → Inkling 2 Mini → Lightning.
> The routing experiment that followed (run 49270403542, `PR13_FINAL_RELEASE_READINESS.md`) changed the vocabulary
> default to **Inkling 2 Mini → Lightning → Super VL**. Bolt stays quarantined. The engine results below are unaffected;
> the routing statements describe the route as it was during these runs. The final release decision is in
> `PR13_FINAL_RELEASE_READINESS.md`.

## Where it ran

**No isolated hosted staging exists.**
* The Render service named `vocabist-api-staging` *is* production (`render.yaml`, `docs/ai/ENVIRONMENT.md`).
* The repository has two deployment environments, `main - vocabist-api-staging` (Render) and
  `vocabist-production-db`. Both are production.
* Production was not used as a substitute.

**What was used instead: the repository's own throwaway CI stack** (`.github/scripts/e2e-stack.sh`), which is
genuinely isolated.
* **Database:** a fresh PostgreSQL 16 + pgvector service container on the GitHub runner, with every migration
  applied (001–024, plus 027 job store and 029 AI state and budget ledger).
* **API:** PostgREST behind `/rest/v1`, and the real API (`uvicorn server:app`) with `DB_BACKEND=supabase`. That is
  the production code path, with the durable job store, the AI settings and the token ledger in this database.
* **Credentials:**
  * a JWT secret generated on the runner;
  * throwaway admin accounts;
  * the repository CI key `NVIDIA_API_KEY`, which is not a production credential.

  Everything is discarded with the runner.
* **Word bank: 972 published words, no production data.**
  * The 767 headwords, with level and part of speech, of the committed calibration population
    (`tests/fixtures/embedding_calibration_v2_full/population.json`).
  * The 293 repository entries (`content_batches`, `seed_data`, expressions); some overlap the 767.
  * By level: A1 144, A2 187, B1 252, B2 210, C1 101, C2 78.
* **Model chain: the configured route at the time, Super VL → Inkling 2 Mini → Lightning** (since changed to Inkling
  first; see the note at the top). Bolt is quarantined. There
  were no mocks: every call went to NVIDIA.
* **Bounds** (throwaway stack only):
  * `AI_TOKEN_BUDGET_VOCABULARY_GENERATION=6000000` (the daily ledger refuses any call beyond it);
  * `AI_MONITOR_SCHEDULER=off`;
  * engine defaults unless a phase below names a **stricter** limit.

  No budget was raised.

Driver: `backend/tools/vocab_generation_validation.py`. Workflow: `.github/workflows/vocab-generation-validation.yml`.

| Run | Commit | Phases |
|---|---|---|
| [49245251439](https://github.com/vocabl/Vocabist/actions/runs/49245251439) | `8fa0150` | Bolt checks; 50, 100, 250 at the defaults; 500 with at most 30 batches per run |
| [49249690827](https://github.com/vocabl/Vocabist/actions/runs/49249690827) | `e4bd8a4` | Bolt checks; 50, 100, 250, 500 at the defaults; continuation; hard limit with Resume; 500 with 8 batches per run |

Jobs ran one after another in one database per run. Every saved word joins the bank, so later jobs face a larger
bank.

## Results

All jobs used part of speech "mixed" and standard enrichment. Levels: 50 → A2, 100 → B1, 250 → B2, 500 → any.
Tokens are as the provider reported them. "Failed" means calls that did not return usable output, including retries
the gateway recorded.

### Engine defaults (150 batches, 3,600 s, 5× checkpoint / 25× hard limit, 2M tokens per job)

| Run | Requested | Accepted | Status (reason) | Candidates | Duplicates: bank / in job | Batches (failed) | Resumes | Tokens (on failed calls) | Tokens per word | Time |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 50 | **50** | COMPLETED (target reached) | 54 | 2 / 0 | 3 (0) | 0 | 10,090 (0) | 202 | 50 s |
| 1 | 100 | **100** | COMPLETED | 115 | 13 / 0 | 6 (0) | 0 | 25,940 (0) | 259 | 130 s |
| 1 | 250 | **250** | COMPLETED | 296 | 32 / 9 | 15 (0) | 0 | 69,871 (4,053) | 279 | 260 s |
| 1 | 500 (30 batches per run) | **500** | COMPLETED | 517 | 8 / 8 | 27 (1) | 0 | 178,821 (47,725) | 358 | 811 s |
| 2 | 50 | **50** | COMPLETED | 58 | 6 / 0 | 3 (0) | 0 | 9,483 (0) | 190 | 70 s |
| 2 | 100 | **100** | COMPLETED | 105 | 2 / 0 | 6 (0) | 0 | 32,668 (4,097) | 327 | 180 s |
| 2 | 250 | **250** | COMPLETED | 302 | 44 / 4 | 16 (1) | 0 | 86,894 (17,994) | 348 | 381 s |
| 2 | 500 | **500** | COMPLETED | 551 | 24 / 14 | 30 (3) | 0 | 184,916 (43,894) | 370 | 851 s |

### Safety-limit phases (run 2; each limit stricter than the default)

| Phase | Setting | Requested | Accepted | Runs (resumes) | Status (reason) of each run | Candidates | Duplicates: bank / in job / inflection | Batches (failed) | Tokens | Time |
|---|---|---|---|---|---|---|---|---|---|---|
| Continuation | checkpoint 1× (250), hard limit 400 | 250 (B2) | **250** | 1 (0) | COMPLETED. Log: "candidate checkpoint 251 reached; continuing: last batches yielded 76.0% new words (hard limit 400)" | 378 | 120 / 4 / 0 | 23 (4) | 132,418 | 581 s |
| Hard limit | checkpoint 1×, hard limit 200 per run | 250 (C1) | **250** | 3 (2) | 1: PARTIAL, `candidate_budget_exhausted` at exactly 200 candidates, 109 saved, "Resume to continue". 2: PARTIAL, same limit at 400 cumulative, 234 saved (continued past its 147 checkpoint at 67.4%). 3: COMPLETED | 422 | 160 / 8 / 1 | 23 (2) | 167,094 | 951 s |
| Resumes | 8 batches per run | 500 (any) | **426** | 6 (5) | PARTIAL `batch_limit` six times: 155 → 181 → 265 → 301 → 363 → 426. Stopped at the 5-resume maximum | 586 | 45 / 102 / 0 | 36 (12) | 277,810 | 1,512 s |

The resume phase stopped at 426 of 500 because of two deliberate test limits, not an engine fault:
* 6 runs × 8 batches = 48 model calls, of which 12 failed because every model of the route failed (rate limits and
  malformed output).
* The engine's existing 5-resume maximum.

With the default 150 batches, the same request finished in one run twice (30 and 27 batches). Progress was never
lost and never repeated across the six runs. The 102 in-job duplicates are the model re-proposing its own earlier
words: once a job has more words than the exclusion list keeps, the oldest ones drop out of the prompt. The
deduplication caught all of them.

### Accepted words, checked in the database

These checks ran after every phase.

| Check | Result |
|---|---|
| Duplicate `canonical_key` among all words | 0 in both runs: 1,836 AI words plus the 972-word bank in run 2 |
| Saved AI words not in REVIEW | 0 |
| Job words overlapping the seeded bank | 0 for every job |
| Words claimed by two jobs | 0 |
| `word_ids` per job: unique, equal to `valid_count`, all saved as `AI_GENERATED` | yes for every job, including the 6-run job (426 of 426) |
| No overshoot (`valid_count ≤ requested`, a database constraint) | held |

## Provider failures

Usage events (one per HTTP attempt, retries included), run 2:

| Model | Attempts | Failed | Failure codes |
|---|---|---|---|
| Super VL (primary) | 299 | 265 (89%) | `rate_limited` (in every job), `malformed_output` (in some) |
| Inkling 2 Mini | 126 | 35 (28%) | `malformed_output`, `timeout` (2) |
| Lightning | 61 | 48 (79%) | `rate_limited`, `malformed_output` |
| Bolt | **0** | – | quarantined; never called |

* **Super VL failed 89% of its attempts.** It was refused with HTTP 429 in every job, at about 4 calls per minute
  with this key, and sometimes returned malformed output. Inkling 2 Mini served most batches.
  * Fallback worked every time a later model could answer.
  * When every model failed (22 failed batches in run 2), the engine waited and retried instead of stopping.
  * No job ended because of a provider failure while a fallback was available.
  * The consecutive-failure limit (4) was never reached.
* **Super VL's 429s cost latency, not tokens.** Its 429 attempts cost 0 tokens, but each batch first spends a refused
  Super VL attempt and its retry before falling back. Whether to change the primary was left to the routing
  experiment, which then made Inkling 2 Mini the primary (`PR13_FINAL_RELEASE_READINESS.md`, sections 2 and 3).
* **The Bolt health ping on 2026-12-14 still answered HTTP 400 "DEGRADED function cannot be invoked."** The
  reactivation conditions are not met.

## Bolt quarantine, verified through the real API

| Check | Result |
|---|---|
| `GET /admin/ai/routing`, vocabulary_generation | chain `super-vl → inkling-2-mini → lightning`; Bolt listed in `quarantined_models` |
| `PUT /admin/ai/routing` with Bolt in the vocabulary chain | HTTP 400 "'nemotron-bolt' is quarantined for vocabulary_generation: …" |
| `POST /admin/ai/jobs` with `"model": "nemotron-bolt"` | HTTP 400 "quarantined for vocabulary generation" (refusal added in this validation; before, the router silently dropped the model) |
| Legacy override with Bolt **first**, written straight into `ai_settings` as if saved before the quarantine | routing view shows the saved chain plus the warning "quarantined model(s) nemotron-bolt in this chain are never called". A live 10-word job under it COMPLETED with **0 Bolt calls** in both runs. |
| `GET /admin/ai/models` | Bolt `enabled: true`, with `quarantined_tasks` naming only vocabulary_generation and the reason |
| Other tasks | unchanged default chains containing Bolt, and Bolt resolves in each: classification, vocabulary_enrichment, translation, ai_coach, content_review, practice_generation, advanced_vocabulary_analysis, advanced_agentic_task |

## Continuation and safety limits

| Limit | Observed |
|---|---|
| Candidate checkpoint | Passed only while recent yield was at least 5%. The log names the yield and the hard limit. |
| Hard candidate limit | The run stopped at exactly the limit (200), with an accurate detail. Resume started a new run with its own limit computed from the remaining words. The stop detail now reads "200 allowed: the smaller of 25x the 250 needed and the per-run maximum of 200". |
| Batch limit per run | Exactly 8 model calls per run (successful plus failed), `batch_limit`, then Resume continued. |
| Resume maximum | Enforced at 5 resumes. |
| Time and token limits | Not reached. The longest run took 581 s of 3,600; the largest job used 277,810 of 2,000,000 tokens. |
| Daily ledger | 891,283 tokens in run 2, under the 6,000,000 cap. |

## Token and cost accounting

For every job (14 jobs over the two runs), the job's own counter equals the sum of `tokens_used` over its usage
events in `ai_usage_events`, exactly. The provider-reported figure equals that total minus the flagged estimates.

| Job (run 2) | Job tokens | Usage events (sum) | Provider-reported | Estimated | Ledger charged |
|---|---|---|---|---|---|
| 50 | 9,483 | 9,483 | 9,483 | 0 | 9,483 |
| 100 | 32,668 | 32,668 | 32,668 | 0 | 32,668 |
| 250 | 86,894 | 86,894 | 86,894 | 0 | 86,894 |
| 500 | 184,916 | 184,916 | 184,916 | 0 | 184,916 |
| Continuation 250 | 132,418 | 132,418 | 132,418 | 0 | 132,418 |
| Hard limit 250 | 167,094 | 167,094 | 166,300 | 794 | 173,094 |
| Resumes 500 | 277,810 | 277,810 | 277,058 | 752 | 283,810 |

* **The two differences are timeouts, as designed.** In the hard-limit and resume jobs, the daily ledger charged
  6,000 more than the job's counter. In each job one Inkling call timed out. The job counts the prompt estimate (794
  and 752 tokens, flagged estimated). The ledger charges the full reservation, because a timed-out call may have been
  billed. This is documented in `docs/ai/VOCABULARY_GENERATION_REGRESSION.md`.
* **Cost: no estimate is possible.** `ai/pricing.py` has no verified price for these NVIDIA API Catalog models; the
  endpoints are rate limited, not billed per token. Tokens per accepted word were 190–370 at the defaults and
  530–670 under the stricter test limits. The production jobs in the regression report used 4,385 and 1,371.

## Acceptance criteria

| Criterion | Result |
|---|---|
| 50 words complete without premature candidate-budget exhaustion | **Met.** 50/50 twice: 54 and 58 candidates, checkpoint 250 |
| 100 words complete under the configured safe budget | **Met.** 100/100 twice: 115 and 105 candidates of 500; 6 batches of 150 |
| 250 words complete or report a legitimate, accurate limit | **Met.** 250/250 twice at the defaults. Under a deliberate 200-candidate limit: accurate `candidate_budget_exhausted`, then COMPLETED after 2 resumes |
| 500 words continue across batches and resumes without losing or duplicating accepted words | **Met.** 500/500 twice in one run (27 and 30 batches). Forced to 8 batches per run: 6 runs with monotonic progress to 426, no repeated or lost word, stopped at the explicit resume maximum |
| Provider failures don't end a job while a fallback is available | **Met.** 22 batches in run 2 (1 in run 1) failed on every model and were retried; no job ended on a provider error. Super VL failed 89% of its attempts and Inkling served |
| Token and cost accounting reconciles with provider usage | **Met for tokens:** exact per job, with the documented timeout difference in the ledger. Cost: no verified price |

## What this validation does not show

* **It does not reproduce production's duplicate pressure.** Duplicates here were 2–15% at the defaults, against
  81–90% in the production jobs. The production bank, its saved AI words in REVIEW and the job settings used there
  are unknown and were not read. The duplicate-heavy behaviour is covered by the mocked regression tests, which
  reproduce Job 1 under the old engine.
* **One provider key, one day.** Super VL's rate limiting may differ with the production key.
* **Standard enrichment and part of speech "mixed" only.**

## Readiness of PR #13

Ready for a separately approved release. This validation found no blocking issue. It made two small changes to the
PR:
* a generation job with a quarantined model now gets a clear HTTP 400;
* the hard-limit stop detail is worded more clearly.

PR #13 now also contains this validation's tooling: the driver, the workflow, a `live` mode in `e2e-stack.sh`, and
this document. The branch is merged with the current `main` (conflicts in the CI test list and `.gitleaksignore`
resolved). Before release:
1. Review the diff.
2. The primary model: decided afterwards by the routing experiment, which made Inkling 2 Mini the primary.
3. Release with the usual `[skip render]` merge and a manual deploy.
4. Watch the first production jobs: candidates per accepted word, `stop_reason`, and per-model failures in the job
   view.

No production configuration needs to change. The engine defaults ship with the code, and production has no saved
vocabulary routing override (the owner's read-only SQL, `PR13_FINAL_RELEASE_READINESS.md` section 10.1).
