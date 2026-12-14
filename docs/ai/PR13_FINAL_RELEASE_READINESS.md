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
2. Before deploy, the owner reads the saved `vocabulary_generation` override with one of the read-only methods in section
   10.4, then applies the decision table in 10.3. If an override exists, the owner decides whether to keep it or reset it
   to the default ("Use default routing").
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

**CONDITIONAL GO on the code** (this section). The production routing preflight in section 10 is a separate result.
It is **NO-GO until one read-only check is done**, because the saved production override could not be read.

* **Why GO on the code.** The regression fixes hold: continuation, the hard limit with resume, Bolt quarantine and token
  accounting were validated live twice. The routing change is backed by two repetitions on four target sizes plus the probe.
  The frontend and admin-web are compatible and their CI is green.
* **Conditions:**
  * backend CI green on the final commit;
  * the owner's review;
  * checklist step 2: the production routing override is checked before deploy, because an override would silently keep
    Super VL first.

## 10. Production routing preflight

Done on 2026-12-14 against PR #13 at `974a5d5`. No production setting, database row, migration, merge or deployment was
changed, and no credential was read or printed. The only production-related reads were GitHub's public deployment
records and the logs of earlier production workflow runs.

### 10.1 Result: NO-GO until the saved override is read

**The saved `vocabulary_generation` override is UNVERIFIED.** I found no authorized read-only mechanism I could use:

| Mechanism | Why it was not used |
|---|---|
| `GET /api/admin/ai/routing` (admin Task Routing screen) | Needs a production admin session. None is available to this session, and using someone's session would not be authorized. |
| `public.ai_settings` in the production database | The only route is the protected environment `vocabist-production-db`: a required reviewer, and `prod-db-migrations.yml` runs only on `main`. None of its read-only stages (`audit`, `ai-audit`, `jobs-audit`) reads `ai_settings` contents. Adding a stage would mean changing `main`, which is out of scope. |
| Earlier documents | `AI_FINALIZATION_AND_MIGRATION_READINESS.md` lists saved overrides as UNVERIFIED. `DURABLE_OPERATIONAL_STATE_DESIGN.md` infers that the 2026-12-11 deploy wiped them, but marks that inference UNVERIFIED. Neither is evidence of today's state. |

I did not guess the override. The result moves to GO or CONDITIONAL GO as soon as the owner reads it (10.4).

### 10.2 What production runs now

These facts come from GitHub's deployment records and the production workflow logs:

* **API.** The Render deployment of `6e56fcd` (merge of PR #10) has been `success` since 2026-12-13 16:29 UTC (deployment
  8515632960). Its default vocabulary chain is **Super VL → Bolt → Inkling 2 Mini → Lightning**, with no quarantine
  (`TASK_QUARANTINE` does not exist in that commit).
* **Where overrides live.**
  * That code has the durable AI state (H-1). Migration 029 was applied on 2026-12-12: run
    [49000139526](https://github.com/vocabl/Vocabist/actions/runs/49000139526), `M029_RESULT APPLIED`.
  * In database mode, a saved override is the row `public.ai_settings` with key `routing:vocabulary_generation`, value
    `{"chain": [...], "enabled": bool}`. Every change is also recorded in `ai_settings_audit`.
  * "Use default routing" (`PUT {chain: [], enabled: false}`) deletes that row.

### 10.3 Default and saved override after PR #13 is deployed

`router.configured_chain` uses a saved override whenever it is `enabled` and its chain is not empty. Otherwise it uses the
code default. `resolve_chain` then removes every model that is quarantined for the task, disabled, or lacks the
capability. The quarantine applies to overrides and to `prefer_model` as well.

| Saved state in production | Effective vocabulary chain after PR #13 | Outcome |
|---|---|---|
| No row, or `enabled: false`, or an empty chain | **Inkling 2 Mini → Lightning → Super VL** (the new default) | GO |
| Override equal to the old default (`super-vl, bolt, inkling-2-mini, lightning`) | Super VL → Inkling 2 Mini → Lightning. Bolt is dropped, the routing screen shows "quarantined model(s) nemotron-bolt in this chain are never called", and Super VL stays first. Validation run 49249690827 tested a saved override with Bolt in it (`bolt, super-vl, inkling-2-mini, lightning`, `legacy_override_job`): Bolt was not called and the job completed. | CONDITIONAL GO: an authorized decision is needed to keep it or reset it |
| Any other override without Bolt | Exactly the saved chain. The new default has no effect. | CONDITIONAL GO, same decision |
| Override whose only model is Bolt | An empty chain. Every vocabulary job fails ("no model in this chain can serve the task") until the chain is changed. | NO-GO until the owner decides |

`is_override` in the routing view is `true` whenever a chain is saved, even a disabled one. Read `enabled` as well.

### 10.4 The read-only check that completes the preflight (owner, before deploy)

Use any one of these. Each is a read and changes nothing:

* Admin app, **Task Routing** screen, row "vocabulary generation". Note the label ("custom override" or "default") and the
  chain.
* `GET /api/admin/ai/routing` with an admin session. Note `task == "vocabulary_generation"`: `is_override`, `enabled`,
  `chain`, `default_chain`.
* In the Supabase SQL editor:
  `SELECT value, version, updated_at FROM public.ai_settings WHERE key = 'routing:vocabulary_generation';`
  Zero rows means no override.

Record the result in the PR. Then apply the table in 10.3. If an override exists, keeping or resetting it is a release
decision for the owner. This preflight did not change it.

### 10.5 Rollback instructions (`OPERATIONS.md`), checked against the code

| Instruction | Check |
|---|---|
| Reset an override with "Use default routing" or `PUT {chain: [], enabled: false}` | Correct. `state_store.set_routing` deletes the row (audited) when the chain is empty and `enabled` is false. |
| Disable Inkling 2 Mini | Correct. The model toggle is global, and by default Inkling is only in the vocabulary chain, which keeps Lightning → Super VL. The text now says the toggle is global. |
| Override `nemotron-super-vl, inkling-2-mini, nemotron-lightning` | The chain is valid: `validate_chain` accepts it and refuses any chain containing Bolt with 400. **Fixed:** the text called this "the order before PR #13", but production's order before PR #13 also has Bolt second. It now reads "the pre-PR #13 order without Bolt". |
| Redeploy the previous image | **Added.** No schema changed. The previous image restores Bolt as the first vocabulary fallback, with no quarantine, where Bolt's degraded 400 ended jobs as `provider_configuration`. So the override row is the preferred rollback for routing problems. |
| Revert the `DEFAULT_ROUTING` commit | Correct. An override is unaffected either way. |

### 10.6 Other task types are unaffected

I compared `DEFAULT_ROUTING` in the production commit `6e56fcd`, on `origin/main` and in PR #13 for all 14 tasks.
**Only `vocabulary_generation` differs.** The other 13 are identical, including the 8 tasks whose chains contain Bolt:

* `vocabulary_enrichment`
* `advanced_vocabulary_analysis`
* `practice_generation`
* `classification`
* `translation`
* `advanced_agentic_task`
* `ai_coach`
* `content_review`

The other code changes are all opt-in:

* `TASK_QUARANTINE` has a single entry, `vocabulary_generation` → `nemotron-bolt`.
* The gateway's `exclude_models` defaults to none, and only generation jobs pass it.
* The 429 cooldown is off by default.

Live check (validation run 49249690827, `bolt_checks.json`, `other_tasks_with_bolt`): in each of those 8 tasks, Bolt still
resolves and the chain equals its default.

### 10.7 Bolt quarantine for `vocabulary_generation`

Enforced at every entry point, in code and tests on `974a5d5`, and live in run 49249690827:

* the default chain does not contain Bolt;
* `resolve_chain` drops it from a saved override and from `prefer_model`;
* `PUT /admin/ai/routing` with Bolt answers 400 (`admin_override_with_bolt`: 400);
* `POST /admin/ai/jobs` with `model: nemotron-bolt` answers 400 (`job_with_preferred_bolt`: 400);
* in a job under a legacy override that contains Bolt, Bolt is not called (`legacy_override_job.bolt_called`: false);
* the models view reports `quarantined_tasks.vocabulary_generation`;
* in the routing experiment, Bolt made 0 calls in all 24 jobs.

### 10.8 Do admin diagnostics communicate exclusions and fallback?

| Signal | Shown? | Where |
|---|---|---|
| Fallback chain and override status | Yes | Admin app Task Routing: primary → fallbacks, timeouts, policy text ("Falls back …"), "custom override" or "default", "Use default routing". Admin-web Settings: "Custom" or "Default" |
| Bolt in a saved vocabulary override | Yes, as a warning | Routing screen warning: "quarantined model(s) nemotron-bolt in this chain are never called for this task" (`routing_view` `warnings`, rendered by `frontend/app/admin/routing.tsx`) |
| Bolt quarantine when the chain is the default | No | `quarantined_models` and `quarantined_tasks` are returned but no screen renders them. An admin sees it only as a 400 message when choosing Bolt |
| Per-job fallback | Yes | Jobs screen: "Model: … (fallback used in N batches)"; "Model calls: model N calls (M failed)"; each batch log line tags the serving model "[… fallback]" |
| Models excluded during a run | Partly | The `excluded_models` field is not rendered. The expanded job log does show "model X skipped for the rest of this run (reason)" and "rate limited (429), skipped while cooling down: X". The log keeps the most recent lines only (`log_cap`) |
| Job stop reasons (all models skipped, provider configuration, hard limit) | Yes | The server's `stop_detail` sentence is shown verbatim and names the skipped models. Covered by the frontend test added in `22c7806` |

The gaps are about visibility, not correctness: quarantine with the default chain, and exclusions only in the log. They do
not block the release. A small follow-up could render `quarantined_models` on the routing row and `excluded_models` on the
job card.

### 10.9 Preflight verdict

**NO-GO, pending the single read-only check in 10.4.** No routing or safety defect was found in PR #13:

* other tasks are unchanged;
* the Bolt quarantine holds;
* the rollback steps are correct after the two fixes in 10.5.

The open item is the unverified production override. If it turns out to be Bolt-only, vocabulary generation would stop
working after deploy. Once the owner records the override:

* no row, or disabled: **GO** through the approved release process;
* an override exists: **CONDITIONAL GO**, and the owner decides to keep or reset it;
* a Bolt-only override: **NO-GO** until it is changed.

PR #13 stays open, draft and unmerged. Nothing was deployed.
