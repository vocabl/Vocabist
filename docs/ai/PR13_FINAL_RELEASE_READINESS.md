# PR #13 final release readiness: provider routing and frontend audit

**Final decision: GO** (section 9). Production has no saved `vocabulary_generation` override (owner's read-only SQL, section
10), so after deploy the effective vocabulary order is **Inkling 2 Mini → Lightning → Super VL**, with Bolt quarantined
for that task only. The only remaining step is the owner's separate merge and deployment authorization.

**Deployment scope:** merging deploys all 36 commits since `6e56fcd`, including Track B, without migration 030. That was
audited separately and found safe (Option A): `PR13_DEPLOYMENT_SCOPE_AUDIT.md`.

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
* **A saved admin override would win over this default.** Production has none for `vocabulary_generation`: the owner's
  read-only SQL on 2026-12-14 returned no rows (section 10.1).

Tests updated for the new order:

* `test_ai_platform`, `test_ai_registry_phase2` (the evidence test now asserts the routing-experiment facts),
  `test_ai_gateway_phase2` (default-route fallback walk) and `test_ai_admin_phase2`.
* `test_ai_model_compat` (Bolt quarantine: Inkling serves instead).
* `test_vocab_generation_regression` (the reservation test now reads the order from `DEFAULT_ROUTING`; `test_7b_…`
  pins the new vocabulary order and the 13 other default chains to their pre-PR #13 values).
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
| Final head | section 9.1 | |
| Routing experiment, mocked job | [49270403542](https://github.com/vocabl/Vocabist/actions/runs/49270403542) | generation, regression and durability suites green |

**Diff audit** (`origin/main...HEAD`):

* **Branch state.** The branch contains `origin/main` at `5a0be68` (merged in `d1434e5`) without conflicts. The 8 main
  commits merged last touch only the content library and the content pipeline. No migration file was added or changed.
* **Secrets.** The repository secret check (`scripts/secret_check.py`) and the Secret scan workflow pass on the final
  head. The committed results hold no key: the experiment workflow's leak check greps every output for the key.
* **Production configuration.** None was changed. The only default that changed is the `vocabulary_generation` order.
* **Bolt cannot enter `vocabulary_generation`.**
  * `TASK_QUARANTINE` is checked by `resolve_chain` (default, override and `prefer_model`) and `validate_chain`
    (`PUT /admin/ai/routing` answers 400).
  * `create_job` answers 400 for a quarantined model.
  * Bolt made 0 calls in all 24 experiment jobs and in both validation runs.
* **Bolt stays elsewhere.** It remains in its 8 other task routes, unchanged (section 10.5).
* **Limits are enforced.**
  * Each run has a candidate checkpoint at 5 × the remaining words. Past it the run continues only while it still
    makes progress, up to a hard ceiling of `min(4000, 25 × remaining)` candidates (the validation run lowered the 4,000
    cap to 200 to force the hard stop). Each run is also limited to 150 batches, a run time limit and 4 consecutive
    whole-chain failures. The job's token budget (default 2,000,000), the cost budget and the task's daily token budget
    apply throughout. A job can be resumed at most 5 times.
  * After a truncated (malformed) or timed-out batch the next batch is halved (never below the minimum size) and grows
    back after a success. Timeouts and failed batches never count as candidates.
  * The hard limit stops as PARTIAL and resumable (validation run 49249690827).
* **Resume preserves words.**
  * Resume keeps saved words and `seen_keys`.
  * It clears `excluded_models` and the cooldowns.
  * The validation run verified six runs of one job (five resumes, the maximum) with no repeated word.
* **Dedup is deterministic.** It uses prefix exclusions and normalised keys, and is covered by the regression tests.
* **Reservations are finalized once.** Every reservation is settled or released exactly once (regression test 12). In
  all 24 experiment jobs the job's tokens equal its usage events.
* **Failures are classified.** Each failure is `rate_limited`, `malformed_output`, `timeout`, `bad_request` or degraded.
  A fallback's 400 excludes that model for the run instead of ending the job.

## 7. Risks and remaining limitations

None of these blocks the release. Each one has a monitoring step in section 8.

1. **The 429 evidence comes from the CI key.** The production key was not tested. If it is on another tier, Super VL may
   behave better there. The new order is still safe in that case: Inkling had 0 429s in 308 attempts and a valid-output
   rate at least as good as Super VL's.
2. **One model carries most of the load.** Inkling 2 Mini is now the primary, and both fallbacks answered 429 often on
   the CI key. If Inkling degrades, expect slower jobs and more failed batches.
3. **Lightning as the first fallback was specified, not chosen.** Inkling → Super VL → Lightning was not tested.
4. **Malformed output costs tokens.** It was 11% of Inkling's answers and 33% of Super VL's. Under the new order about
   11% of tokens (65,901 of 574,780) went to discarded answers.
5. **The UI does not show quarantine or model exclusions as fields.** Exclusions appear in the job log only. Frontend
   CI is not a PR gate (it was run by manual dispatch for this PR).
6. **No live production check was performed.** Everything live ran on the throwaway CI stack. Production behaviour is
   inferred from the same code and the confirmed absence of an override.

## 8. Release checklist and post-release monitoring

Before deploy:

1. Owner reviews PR #13, marks it ready for review and merges it. CI is green on the final head (section 9.1).
2. **Routing override: done.** The owner's read-only SQL returned no rows (section 10.1). Nothing to keep or reset.
3. Deploy through the approved process. No migration is part of this PR.
4. Leave `VOCAB_GEN_RATE_LIMIT_COOLDOWN_S` unset (the cooldown stays off).

Right after deploy (read-only checks):

5. `GET /api/admin/ai/routing`, row `vocabulary_generation`:
   * `chain` is `inkling-2-mini, nemotron-lightning, nemotron-super-vl`;
   * `is_override` is false;
   * `quarantined_models` lists `nemotron-bolt`.
6. One 50-word job completes, with `inkling-2-mini` in `models_used` and no `nemotron-bolt` entry in `model_calls`.

Monitoring for the first week of vocabulary jobs:

7. Per job, watch `status`, `failed_batches`, `fallback_batches` and `model_calls` (failures per model). On the Usage
   screen, watch the vocabulary fallback rate.
8. Act on these thresholds. They come from the experiment's configuration B: 1 failed batch in 99, and 8 fallback
   batches in 99.
   * Act if jobs start ending PARTIAL or FAILED for `provider_unavailable`.
   * Act if more than about 10% of a job's batches fail.
   * Act if more than a third of Inkling's calls fail.
9. If one of those happens, use the routing-only rollback in `OPERATIONS.md` ("Vocabulary generation rollback", option 1)
   first. Roll back the image (option 2) only if the PR #13 code itself is at fault.

## 9. Decision

**GO.** Every GO criterion is met:

| Criterion | Evidence |
|---|---|
| No saved production routing override | The owner's read-only SQL on 2026-12-14 returned no rows (section 10.1) |
| The PR head has the expected order | `DEFAULT_ROUTING[vocabulary_generation]` is `inkling-2-mini, nemotron-lightning, nemotron-super-vl`. It is pinned by `test_7b_…`, `test_ai_platform` and `test_ai_registry_phase2` |
| Bolt quarantine is effective | Section 10.4: default, override, `prefer_model`, both admin write endpoints and runtime fallback |
| Other task routes are unchanged | Section 10.5: all 13 other default chains equal the production image's, pinned by `test_7b_…` |
| Required CI passes | Section 9.1, on the exact final head |
| No blocking defect, conflict or security issue | Section 6 diff audit. The secret scan and the repository secret check pass. Mergeable with `main`, no conflicts |
| Rollback documentation is correct | Section 10.6 and `OPERATIONS.md` "Vocabulary generation rollback" |

The PR #13 release-readiness task is closed. The only remaining action is the owner's separate merge and deployment
authorization.

### 9.1 CI on the final head

All runs below are on **`471d798`**, the last commit that changes code or tests. It contains `origin/main` at `5a0be68`.
The commit after it only fills in this table; its CI is listed in the PR #13 final status comment.

| Workflow | Run | Outcome |
|---|---|---|
| Backend tests, `test` | [49355322105](https://github.com/vocabl/Vocabist/actions/runs/49355322105) | **1,699 passed**, 0 failed, 0 skipped (includes `test_7b_pr13_changes_the_vocabulary_route_only`) |
| Backend tests, `postgres` | same run | 225 passed, then 2 passed (Smart Review timings); migrations 001-024 twice, audits and the migration-driver rehearsal pass |
| Backend tests, `e2e-api` | same run | API without providers, with the NVIDIA stub, the admin-web BFF against the API, the production smoke test and the migration-020 stage, all against the throwaway stack: success |
| Backend tests, `docker`, `powershell-5-1` | same run | success |
| Frontend checks | [49355327713](https://github.com/vocabl/Vocabist/actions/runs/49355327713) | `npm test` 408 of 408 passed; `tsc --noEmit` clean; `eslint .` clean; Expo SDK check: "Dependencies are up to date" |
| Admin web checks | [49355333593](https://github.com/vocabl/Vocabist/actions/runs/49355333593) | unit tests 25 of 25; UI tests 35 of 35 (5 files); `next lint --max-warnings 0` no warnings; `tsc --noEmit` clean; production build compiled; smoke test of the built server passed |
| Secret scan (push, pull_request) | [49355324289](https://github.com/vocabl/Vocabist/actions/runs/49355324289), [49355337771](https://github.com/vocabl/Vocabist/actions/runs/49355337771) | Gitleaks (tree and full history) and the pre-commit secret checker: success |

* **Not run for this commit:** the live routing experiment (on `5454ac3`) and the live validation (on `e4bd8a4`). They
  were not repeated because the code changes since then are known and small:
  * the engine cooldown, which is off by default;
  * the change of `DEFAULT_ROUTING` to the exact order the experiment ran as configuration B. B was applied there as an
    admin override, through the same `resolve_chain` path.

  Everything else since is tests, documentation and content-only commits from `main`. Nothing has run live with the new
  order as the code default. The first post-deploy job (section 8, step 6) is that check.
* **Frontend CI is not a PR gate.** It triggers only on pushes to `main`, so it was dispatched manually.

## 10. Production routing

### 10.1 Saved `vocabulary_generation` override: none

On 2026-12-14 the owner ran this read-only query in the production Supabase SQL editor:

```sql
SELECT value, version, updated_at
FROM public.ai_settings
WHERE key = 'routing:vocabulary_generation';
```

It returned "Success. No rows returned." **No saved `vocabulary_generation` override exists**, so there is nothing to
reset or modify. This replaces the earlier preflight result ("override unverified, NO-GO pending one read-only check"),
which is withdrawn.

* **Why this table is the right place.** The production image `6e56fcd` stores AI settings in PostgreSQL: migration 029
  was applied in run [49000139526](https://github.com/vocabl/Vocabist/actions/runs/49000139526), `M029_RESULT APPLIED`.
  A saved override is exactly the row with key `routing:vocabulary_generation`, and "Use default routing" deletes that
  row.
* **What was and was not done here.** No production setting, row, migration or deployment was changed by this work, and
  no credential was read. The SQL was run by the owner. This session did not connect to production.

### 10.2 What production runs now

GitHub's deployment records for the production API ("main - vocabist-api-staging", which is the production Render
service) were checked on 2026-12-14:

* The latest is deployment 8515632960 of **`6e56fcd`** (merge of PR #10), status `success` since 2026-12-13 16:29 UTC.
  No later API deployment exists.
* The newer deployments of `5a0be68` are records of the `vocabist-production-db` environment, which belongs to the
  database and content workflows, not to the API.

This is the deployment record. The running instance itself was not queried. Its vocabulary default is Super VL →
**Bolt** → Inkling 2 Mini → Lightning, with no quarantine (`TASK_QUARANTINE` does not exist in `6e56fcd`).

### 10.3 Effective routing after PR #13 is deployed

`router.configured_chain` uses a saved override only when one is `enabled` with a non-empty chain. Otherwise it uses
`DEFAULT_ROUTING`. `resolve_chain` then removes every model that is quarantined for the task, disabled, or lacks the
capability. That filter applies to the default, to an override and to a preferred model.

* **Effective `vocabulary_generation` order: Inkling 2 Mini → Nemotron Lightning → Nemotron Super VL.** Production has no
  override, so the new default applies as soon as the PR #13 image runs.
* **If an admin later saves an override,** it replaces this default for that task alone. Bolt is still dropped from it,
  and the routing screen shows "custom override" plus a warning if Bolt is in it.
* **"Use default routing"** returns the task to the default.

### 10.4 Bolt quarantine for `vocabulary_generation`

`TASK_QUARANTINE` has one entry: `vocabulary_generation` → `nemotron-bolt`. It is enforced at every entry point:

| Path | Enforcement | Evidence |
|---|---|---|
| Default selection | Bolt is not in the default chain and would be dropped if it were | `test_6_…`; routing experiment: 0 Bolt calls in 24 jobs |
| Saved routing override | `resolve_chain` drops it; the routing view lists it in `quarantined_models` with a warning | `test_6_…`; live `legacy_override_job` in run 49249690827: Bolt not called, job COMPLETED |
| Preferred model | `resolve_chain` drops a quarantined `prefer_model`; `POST /admin/ai/jobs` with `model: nemotron-bolt` answers 400 | `test_6_…`, `test_a_quarantined_model_cannot_be_chosen_for_a_generation_job`; live 400 |
| Admin routing endpoint | `validate_chain` refuses Bolt: `PUT /admin/ai/routing` answers 400 | `test_6_…`; live 400 |
| Runtime selection and fallback | Every chat call of the gateway (`run_chat`, and `run_json` through it) builds its chain with `resolve_chain`, so a fallback can never reach Bolt; per-run `exclude_models` only removes further models | `test_12_…`; 0 Bolt calls in both validation runs and the experiment |
| Other tasks | Bolt remains in its 8 other chains | `test_7_…`, `test_7b_…`; live `other_tasks_with_bolt`: resolved, equal to the default |

### 10.5 Other task types keep their routes

`DEFAULT_ROUTING` was compared for all 14 tasks in the production image `6e56fcd`, on `origin/main` and on the PR head.
Only `vocabulary_generation` differs. The other 13 are identical, and `test_7b_pr13_changes_the_vocabulary_route_only`
now pins them:

* `vocabulary_enrichment`
* `advanced_vocabulary_analysis`
* `practice_generation`
* `classification`
* `semantic_embedding`
* `translation`
* `multimodal_learning`
* `long_document_analysis`
* `advanced_agentic_task`
* `ai_coach_advanced`
* `ai_coach`
* `speech_synthesis`
* `content_review`

The other shared changes are inert for those tasks:

* the gateway's `exclude_models` defaults to none and only generation jobs pass it;
* the 429 cooldown is off by default and lives in the vocabulary engine;
* nothing is quarantined outside `vocabulary_generation`.

### 10.6 Rollback

`OPERATIONS.md` has a "Vocabulary generation rollback" section with two distinct options. They were checked against the
code of both images.

1. **Routing only (preferred).** Save an explicit override such as `nemotron-super-vl, inkling-2-mini,
   nemotron-lightning`, or disable Inkling.
   * Takes effect immediately, with no deploy.
   * **Keeps the Bolt quarantine**, because the PR #13 image still filters it, and `PUT` refuses a chain with Bolt.
   * Undo it with "Use default routing".
2. **Previous image (`6e56fcd`).** Restores the old code completely. No schema changed, so it is safe for data.
   * **It does not keep the quarantine.** The old default puts Bolt second. Bolt's degraded HTTP 400 ended jobs as
     `provider_configuration` there, and an admin could choose Bolt for a job again.
   * Safest way to do it: first save the Bolt-free override from option 1 (for example `inkling-2-mini,
     nemotron-lightning, nemotron-super-vl`), then redeploy. The old image honours a saved override exactly, so Bolt
     stays out of the default chain, but not out of a job that explicitly asks for Bolt.
   * When PR #13 is redeployed later, clear that override with "Use default routing".

### 10.6a Deployment record (15 Dec 2026)

* **Merge:** PR #13 was merged by the owner at 15:01:57 UTC; the merge commit is `3afadda108703677e525f391f27a4d404f7aead3`.
* **First deploy:** Render `dep-dcglcq6q1p3s73d8ke7g` of `3afadda` reported success at 15:03:31 UTC (GitHub
  deployment 8571212752, environment "main - vocabist-api-staging").
* **Current deploy:** `dep-dcglpoo473hc73aq66vg` of `98f4b26` reported success at 15:30:13 UTC. It adds only a
  documentation commit on top of `3afadda`, so the running image has the PR #13 code.
* **Health:** `GET /readyz` on 15 Dec at 15:33 UTC answered 200 with database true, NVIDIA configured true, and `ai_state`
  true in `database` mode.
* **Production read-only check:** `prod-db-migrations` stage `jobs-audit` now has an AI section
  (`tools/prod_migrate.AI_ROUTING_AUDIT_SQL`), tested in `tests/test_pg_ai_routing_audit.py`. It reports:
  * any saved `routing:*` override;
  * model enabled flags;
  * calls per model for `vocabulary_generation` since `PR13_DEPLOYED_AT`, including `bolt_vocabulary_generation_since_pr13`;
  * calls per task since the deploy;
  * reservation states, with reserved-past-expiry and finalized-without-time counts.

  Run 49581200291 waits for the owner's approval, and its result belongs here once it has run.
* **Not run:** a 50-word production generation test. It needs an admin session in production, which this session
  does not have. The safe mechanism exists: generated words are stored as REVIEW drafts, never published. It must
  be started by an admin.

### 10.7 Do admin diagnostics communicate exclusions and fallback?

| Signal | Shown? | Where |
|---|---|---|
| Fallback chain and override status | Yes | Admin app Task Routing: primary → fallbacks, timeouts, policy text, "custom override" or "default", "Use default routing". Admin-web Settings: "Custom" or "Default" |
| Bolt in a saved vocabulary override | Yes, as a warning | "quarantined model(s) nemotron-bolt in this chain are never called for this task" |
| Bolt quarantine with the default chain | No | `quarantined_models` and `quarantined_tasks` are returned but not rendered. An admin sees the 400 sentence when choosing Bolt |
| Per-job fallback | Yes | "Model: … (fallback used in N batches)"; "Model calls: model N calls (M failed)"; batch log lines tag the serving model |
| Models excluded during a run | Partly | The `excluded_models` field is not rendered. The job log shows "model X skipped for the rest of this run (reason)" (recent lines only) |
| Stop reasons | Yes | The server's `stop_detail` is shown verbatim and names skipped models |

These are visibility gaps, not correctness gaps. A possible follow-up is to render `quarantined_models` on the routing row
and `excluded_models` on the job card. It is not needed for this release.
