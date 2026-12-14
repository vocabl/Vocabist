# PR #13 final release readiness: provider routing and frontend audit

Branch `fix/vocab-generation-regression`, PR #13 (draft). Nothing was merged or deployed, no migration was run, and no
production system or data was touched. Every live call used the repository CI key (`NVIDIA_API_KEY`) on the throwaway CI
stack of `.github/scripts/e2e-stack.sh` (PostgreSQL + PostgREST + the real API, migrations 001-029, 972-word fixture
bank). There is no hosted staging: `vocabist-api-staging` is production.

Evidence:

| What | Where |
|---|---|
| Routing experiment, 2 repetitions × 3 configurations × 50/100/250/500 words, plus the 429 probe | [run 49270403542](https://github.com/vocabl/Vocabist/actions/runs/49270403542); raw JSON and `summary.md` in `backend/benchmarks/vocab_routing/results/run-49270403542/` |
| Earlier controlled validation (old order) | runs 49245251439 and 49249690827; `docs/ai/VOCABULARY_GENERATION_VALIDATION.md` |
| Backend, frontend and admin-web CI | section 4 and section 6 |

## 1. Super VL 429: root cause and evidence

**What NVIDIA returns.** The probe (`backend/tools/nvidia_rate_limit_probe.py`, 31 calls, one at a time, 5 s apart)
recorded every status, header and error body.

* Every 429 had the body `{"status":429,"title":"Too Many Requests"}` (`application/problem+json`) and the header
  `nvcf-error-source: upstream_status`. It came back in 37-58 ms, so the request never reached a model.
* No 429 carried `Retry-After`, `x-ratelimit-*` or any other quota header. The 200 responses carried none either.
* Per model, on the same key, interleaved in the same minutes:

| Model | Minimal calls (24 tokens) | Generation calls | Burst of 4 back to back |
|---|---|---|---|
| Super VL | 3 of 5 answered 429 | 3 of 4 answered 429 | 4 of 4 answered 429 |
| Lightning | 3 of 5 answered 429 | 1 of 4 answered 429 | not probed |
| Inkling 2 Mini | 0 of 5 | 0 of 4 | not probed |

**In the jobs** (both repetitions, 24 jobs; per-model counts of every HTTP attempt from the usage events):

| Model | Attempts | 429 | Malformed | Timeout | OK |
|---|---|---|---|---|---|
| Super VL, primary (A) | 216 | 176 (81%) | 13 | 0 | 27 |
| Super VL, with the cooldown (C) | 44 | 39 | 3 | 0 | 2 |
| Super VL, last (B) | 8 | 5 | 0 | 0 | 3 |
| Inkling 2 Mini, all configurations | 308 | **0** | 34 | 2 | 272 |
| Lightning, all configurations | 52 | 27 | 10 | 0 | 15 |

**What this shows.**

* The limit is per model, not per account or key. Inkling answered every request on the same key while Super VL was
  refusing.
* It is not caused by our concurrency. The engine sends one batch at a time, and the probe sent one call every 5 s. Super VL
  still refused most calls.
* It is not a token budget: a 24-token request was refused as often as a 3,500-token one.
* The 429 is decided on NVIDIA's side before the model runs, which is consistent with capacity on the hosted Super VL
  function for this key's tier.

**What is not known (unresolved).** NVIDIA publishes no RPM, TPM or concurrency figure for these hosted functions and sends
no header that states one, so the numeric limit and its window could not be measured. This document does not state one. The
production key was not tested; if it is on a different tier, its 429 rate can differ from the CI key's.

**How the code handles a 429** (unchanged gateway code; checked against the runs):

* `Retry-After`: parsed by `nvidia._raise_for_status`; used for the same-model retry when ≤ 5 s
  (`RETRY_AFTER_INLINE_MAX_S`), otherwise the gateway moves to the next model. NVIDIA sends none, so the policy backoff
  applies (one retry, at most 8 s, jitter 0.25).
* After two final 429s from one provider in one request, the rest of that provider's models are skipped
  (`AI_RATE_LIMIT_SCOPE=auto`).
* Tokens: a 429 costs 0 tokens and its reservation is released (`rate_limited` is in `budget.RELEASE_CODES`). In all 24
  jobs, the job's token total equals the sum of its usage events. The ledger matches too, except in 2 jobs (A, repetition 1, 250
  and 500 words), where it is 6,000 higher. Each of those jobs had one Inkling timeout, which is charged at its reservation by
  design. The waste from 429s is wall-clock time and calls, not tokens.
* Malformed output is classified separately from 429 (`malformed_output`, billed, because the model did work) in every
  job's `by_code` breakdown.

## 2. Routing comparison

| | Order | Change |
|---|---|---|
| **A** | Super VL → Inkling 2 Mini → Lightning | the default before this change |
| **B** | Inkling 2 Mini → Lightning → Super VL | admin routing override on the throwaway stack |
| **C** | A, plus a per-model 429 cooldown | `VOCAB_GEN_RATE_LIMIT_COOLDOWN_S=60` |

C's cooldown works like this:

* A model that answered 429 is skipped for max(Retry-After, 60 s × 2^(n−1)), capped at 900 s.
* The route is never emptied. If every model is cooling, the cooldowns are cleared.

Each configuration started from the seeded bank, with generated words, jobs and model runtime state deleted, and the API
restarted. Repetition 1 ran A B C and repetition 2 ran C B A, one after the other, so they never shared the key.

**Totals over both repetitions** (8 jobs per configuration, 1,800 words requested):

| | Completed | Saved | Batches | Failed batches | Fallback batches | Provider calls | 429 | Malformed | Time (s) | Tokens per saved word | Failed-call tokens |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 8/8 | 1,800 | 110 | 8 | 83 | 328 | 190 (58%) | 26 | 3,014 | 344 | 131,600 |
| **B** | 8/8 | 1,800 | **99** | **1** | **8** | **120** | **10 (8%)** | **11** | **2,173** | **319** | **65,901** |
| C | 8/8 | 1,800 | 110 | 9 | 25 | 180 | 47 (26%) | 23 | 2,613 | 376 | 123,113 |

**Per repetition:**

| | Calls rep 1 / rep 2 | 429 | Time (s) | Tokens per word | Failed-call tokens |
|---|---|---|---|---|---|
| A | 165 / 163 | 104 / 86 | 1,382 / 1,632 | 304 / 384 | 29,775 / 101,825 |
| B | 62 / 58 | 7 / 3 | 1,101 / 1,071 | 321 / 318 | 34,699 / 31,202 |
| C | 82 / 98 | 22 / 25 | 1,172 / 1,442 | 355 / 397 | 43,294 / 79,819 |

**Per target** (seconds, A / B / C, repetition 1; repetition 2):

| Target | Rep 1 | Rep 2 |
|---|---|---|
| 50 | 60 / 50 / 40 | 40 / 50 / 60 |
| 100 | 120 / 120 / 160 | 130 / 200 / 170 |
| 250 | 441 / 300 / 310 | 340 / 260 / 260 |
| 500 | 761 / 631 / 661 | 1,121 / 561 / 951 |

Every job of every configuration completed, so completion rate does not separate them. Per-job rows are in `summary.md`.

**Reading.**

* **Calls, 429s, fallbacks, time and failed batches.** B has the fewest in both repetitions, by a wide margin. Its
  calls are about 2.7× fewer than A's.
* **Tokens per word.** A beat B in repetition 1 (304 against 321), and B beat A in repetition 2 (318 against 384). The
  difference is driven by malformed answers, which are billed. B was the most stable configuration on this measure
  (318-321).
* **Where A's words came from.** Under A, 78 of 110 accepted batches already came from Inkling 2 Mini, the fallback.
  Making Inkling the primary mostly removes the 429 round trip that came before it.
* **C (cooldown) against A.** C cut calls by 45% and 429s by 75%. It did not reduce failed batches (9 against 8) and barely
  changed malformed answers (23 against 26), and it used the most tokens per word. Better than A, worse than B on every measure.
* **Malformed rate per answered call.** Super VL 16 of 48 (33%). Inkling 2 Mini 34 of 306 (11%). Lightning 10 of 25 (40%).
* **Quality** was not re-scored here. The earlier re-benchmark (`MODEL_SELECTION.md`, one run, 30 samples) scored
  Inkling 2 Mini 94.2 against Super VL 85.7, with 30/30 valid JSON against 25/30, so the order change does not trade
  quality for availability on the evidence available.

## 3. Recommended order (implemented, `vocabulary_generation` only)

**Inkling 2 Mini → Lightning → Super VL** (configuration B), in `DEFAULT_ROUTING[VOCABULARY_GENERATION]`
(`backend/ai/router.py`). Of the decision options, this is "make Inkling primary, Super VL as fallback only".

* **Why now.** The decision does not rest on one run. B had the fewest calls, 429s and failed batches in both
  repetitions at every target size, and the shortest or equal-shortest time at 250 and 500 words. The earlier validation run (Super VL 89% failed attempts as
  primary) and the probe (Super VL refused even spaced single calls while Inkling did not) point the same way.
* **Not changed:**
  * Every other task's route. Super VL stays primary for advanced analysis, practice generation, the coaches and the rest.
  * The Bolt quarantine.
  * The gateway's 429 handling.
  * Super VL itself, which is not disabled.
* **The cooldown (C)** stays in the code, off by default (`VOCAB_GEN_RATE_LIMIT_COOLDOWN_S=0`), and tested. It beat A but
  not B, and B combined with the cooldown was not tested, so it is not enabled.
* **Not tested:** Inkling → Super VL → Lightning. Lightning is second only because B was specified that way. Lightning
  answered 429 to 27 of 52 attempts and produced malformed output on 10 of its 25 answers. It was used as a fallback in very
  few batches under B: Lightning and Super VL together served 8 of 99 batches.
* **Risk: one model now carries most of the load.** If Inkling 2 Mini degrades, the chain falls back to two models that
  answer 429 often. `OPERATIONS.md` gives the rollback: disable Inkling, or set the old order as an admin override.
* **A production admin override wins over this default.** Whether one is saved is unverified
  (`docs/product/AI_FINALIZATION_AND_MIGRATION_READINESS.md` lists it as UNVERIFIED). This is a release checklist item.

Tests updated for the new order:

* `test_ai_platform`, `test_ai_registry_phase2` (the evidence test now asserts the routing-experiment facts),
  `test_ai_gateway_phase2` (default-route fallback walk) and `test_ai_admin_phase2`.
* `test_ai_model_compat` (Bolt quarantine: Inkling serves instead).
* `test_vocab_generation_regression` (the reservation test now reads the order from `DEFAULT_ROUTING`).
* `tools/ai_gateway_smoke.py`.

## 4. Frontend and admin-web CI

No file under `frontend/` or `apps/admin-web/` changed on this branch except `frontend/tests/generation-jobs.test.mjs`. That
change adds one test of PR #13 job payloads: the hard-limit sentence, `provider_configuration`, the "every model skipped"
sentence, unknown `excluded_models`, and resume with the remaining target.

| Workflow | Commit | Run | Steps (all succeeded) |
|---|---|---|---|
| Frontend checks | `5454ac3` | [49270510001](https://github.com/vocabl/Vocabist/actions/runs/49270510001) | `npm ci`, tests (all), TypeScript check (full project), lint, Expo SDK compatibility |
| Frontend checks | `92dd1c6` | [49295833247](https://github.com/vocabl/Vocabist/actions/runs/49295833247) | same |
| Admin web checks | `5454ac3` | [49270514756](https://github.com/vocabl/Vocabist/actions/runs/49270514756) | install, unit tests, UI tests, lint, type check, production build, smoke test of the built server |
| Admin web checks | `92dd1c6` | [49295839708](https://github.com/vocabl/Vocabist/actions/runs/49295839708) | same |

* **No frontend build step.** The frontend (Expo) workflow has no build step and `package.json` has no `build` script. The
  Expo SDK compatibility check is the closest step.
* **Frontend CI is not a PR gate.** `frontend-checks.yml` triggers only on pushes to `main` and on manual dispatch, so the
  runs above were dispatched manually. Adding a `pull_request` trigger is recommended, but it was not added here because it
  changes CI for every PR.
* **Admin-web integration tests.** `admin-web-checks.yml` does not run `test:integration`, but the backend workflow's
  `e2e-api` job runs the admin-web BFF against the real API.

## 5. Frontend and API compatibility

**The API changes are additive:**

* `excluded_models` on the job view;
* `quarantined_models` and a warning on the routing view;
* `quarantined_tasks` on the models view;
* HTTP 400 when a job asks for a quarantined model.

No field was removed or renamed, and no status or stop-reason code was added.

| Check | Result |
|---|---|
| Status types | `Job.status` and `stop_reason` are plain `string` in `frontend/src/api/admin.ts`, so there are no strict unions that a new value could break |
| Status labels | `jobStateText` falls back to the raw status |
| Stop reasons | `stopReasonText` shows the server's `stop_detail` first, then a known code, then the raw code (tested with an unknown code) |
| COMPLETED / PARTIAL / FAILED | 100% only when COMPLETED (capped at 99 otherwise). A reason line shows for PARTIAL and FAILED (red for FAILED). `Last error` shows on expanded cards |
| `candidate_budget_exhausted` and the hard limit | One code. The backend's `stop_detail` sentence, for example "Stopped at the hard candidate limit … Resume to continue.", is what is shown |
| `provider_configuration`, rate limiting | Shown through `stop_detail`. There is no separate rate-limit stop code: a run whose models were all skipped ends as `provider_unavailable` with a sentence naming them |
| Resume | `POST /admin/ai/jobs/{id}/resume` with no body still exists and accepts an empty body. The button reads "Resume for the remaining N words" and is shown when `resumable` is true. A 409 detail object carries `message`, which `api()` displays |
| Bolt quarantine visibility | Not shown in either UI: they ignore `quarantined_models`, `quarantined_tasks` and `excluded_models`, harmlessly. Admins see Bolt's absence in the chain, the job's "Model calls" line, and the 400 sentence if they request Bolt |
| AI budget and token displays | Tokens (including failed-call and estimated tokens), token budget and per-model calls are shown. `budgets.cost` is not displayed (pre-existing) |
| admin-web | Has no generation-job screen. Its dashboard counts jobs by status, and those counts are unchanged |

**Gaps, none of them blocking.** These are display gaps, not crashes:

* Quarantine and `excluded_models` are not visible in the UI.
* `Job.tokens` is typed narrower than the payload.
* Frontend CI does not run on PRs.

## 6. Backend test results

| Commit | Run | Result |
|---|---|---|
| `dc8ab49` | [49266949227](https://github.com/vocabl/Vocabist/actions/runs/49266949227) | 1,692 passed |
| `5454ac3` (cooldown, probe, experiment) | [49270505356](https://github.com/vocabl/Vocabist/actions/runs/49270505356) | 1,695 passed; postgres, docker, e2e-api and PowerShell jobs green |
| `92dd1c6` (new order, merged with main) | [49295825750](https://github.com/vocabl/Vocabist/actions/runs/49295825750) | 1 failed, 1,695 passed: `test_ai_model_compat` still expected Super VL to serve; fixed in `22c7806` |
| `22c7806` (fix + this document) | [49296973820](https://github.com/vocabl/Vocabist/actions/runs/49296973820) | 1,696 passed; postgres, docker, e2e-api and PowerShell jobs green. Frontend [49296980386](https://github.com/vocabl/Vocabist/actions/runs/49296980386) and admin web [49296985869](https://github.com/vocabl/Vocabist/actions/runs/49296985869) green |
| Routing experiment, mocked job | [49270403542](https://github.com/vocabl/Vocabist/actions/runs/49270403542) | generation, regression and durability suites green |

**Diff audit** (`origin/main...HEAD`):

* **Branch state.** The branch contains `origin/main` (`e832894`, merged in `92dd1c6`) without conflicts. No migration file
  was added or changed.
* **Production configuration.** None was changed. The only default that changed is the `vocabulary_generation` order.
* **Bolt cannot enter `vocabulary_generation`.**
  * `TASK_QUARANTINE` is checked by `resolve_chain` (default, override and `prefer_model`) and `validate_chain`
    (`PUT /admin/ai/routing` answers 400).
  * `create_job` answers 400 for a quarantined model.
  * Bolt made 0 calls in all 24 experiment jobs and in both validation runs.
* **Bolt stays elsewhere.** It remains in the enrichment, classification, practice and advanced-analysis routes,
  unchanged.
* **Limits are enforced.**
  * Continuation is bounded by the per-run candidate limit (25 × remaining, at most 200), model-call, time and
    consecutive-failure limits, plus the token and cost budgets.
  * The hard limit stops as PARTIAL and resumable (validation run 49249690827).
* **Resume preserves words.**
  * Resume keeps saved words and `seen_keys`.
  * It clears `excluded_models` and the cooldowns.
  * Six consecutive resumes were verified in the validation run.
* **Dedup is deterministic.** It uses prefix exclusions and normalised keys, and is covered by the regression tests.
* **Reservations are finalized once.** Every reservation is settled or released exactly once (regression test 12). In
  all 24 experiment jobs the job's tokens equal its usage events.
* **Failures are classified.** Each failure is `rate_limited`, `malformed_output`, `timeout`, `bad_request` or degraded.
  A fallback's 400 excludes that model for the run instead of ending the job.

## 7. Risks

1. **The 429 evidence comes from the CI key.** If the production key is on another tier, Super VL may behave better
   there. The new order is still safe in that case, because Inkling had 0 429s and a valid-output rate at least as good.
2. **One model carries most of the load.** Inkling is now the primary. The two fallbacks both answered 429 often on the CI
   key. If Inkling degrades, expect slower jobs and more failed batches. Rollback is in `OPERATIONS.md`.
3. **A saved production routing override would keep the old order.** Whether one exists is unverified.
4. **Lightning as the first fallback was specified, not chosen.** Inkling → Super VL → Lightning was not tested.
5. **Malformed output costs tokens:** 11% of Inkling's answers, 33% of Super VL's. B had the lowest failed-call tokens, but
   about 11% of its tokens (65,901 of 574,780) still went to discarded answers.
6. **The UI does not show quarantine or model exclusions.** This is cosmetic. Frontend CI is not a PR gate.

## 8. Release checklist

1. Owner reviews PR #13 and marks it ready. CI is green on the final commit (backend, frontend, admin-web, secret scan).
2. Before deploy, read `GET /admin/ai/routing` in production for `vocabulary_generation`. If `is_override` is true, decide
   whether to keep the override or reset it to the default ("Use default routing").
3. Deploy the image. No migration is part of this PR.
4. After deploy:
   * `GET /admin/ai/routing` shows `inkling-2-mini → nemotron-lightning → nemotron-super-vl` with Bolt in
     `quarantined_models`.
   * A 50-word job completes with Inkling in `models_used`, and the `nemotron-bolt` call count is 0.
5. Watch the first larger job's `model_calls` and `failed_batches`. Rollback options:
   * set the override `nemotron-super-vl, inkling-2-mini, nemotron-lightning`;
   * disable Inkling;
   * redeploy the previous image.
6. Leave `VOCAB_GEN_RATE_LIMIT_COOLDOWN_S` unset (off).

## 9. Decision

**CONDITIONAL GO.**

* **Why GO on the code.** The regression fixes hold: continuation, the hard limit with resume, Bolt quarantine and token
  accounting were validated live twice. The routing change is backed by two repetitions on four target sizes plus the probe.
  The frontend and admin-web are compatible and their CI is green.
* **Conditions:**
  * backend CI green on the final commit;
  * the owner's review;
  * checklist step 2: the production routing override is checked before deploy, because an override would silently keep
    Super VL first.
