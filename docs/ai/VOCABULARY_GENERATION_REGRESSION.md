# Vocabulary generation regression (December 2026)

Status: fix on branch `fix/vocab-generation-regression`, based on `main` at `3f799eb`. Draft PR, not merged, not
deployed. No live generation, no production access, no migration, no change to budgets, the Auto-Pinger, search or
the vocabulary bank.

## Summary

The generation engine introduced on 2026-12-10 (`f3bb76d`) is the version that produced 500-word jobs across 100+
batches. Its limits have not changed since. What changed is the environment it runs in, and the engine had no way
to adapt to it:

1. **The candidate budget is a hard ceiling sized for a small bank.** Each run may generate at most
   `max(60, remaining × 5)` candidates (`candidate_factor = 5.0`). That implicitly assumes at least 20% of
   candidates are new. That held while the bank was small. As the bank grows, the model proposes existing words more
   often, the yield drops below 20%, and the 5× ceiling stops the job. Job 1 reached exactly this ceiling: 50 × 5 =
   **250 candidates**, at a 10% yield.
2. **The "do not repeat" list is truncated.** It holds at most 200 words: up to 100 of the job's own words, then a
   random sample of bank words. Once the bank is large, initial-letter focus is used, but the fixed letter groups
   (`s`, `c`, `p`, …) hold far more bank words than the list can carry. Most of the bank words a batch could repeat are
   never shown to the model. That is why 202 of Job 1's 250 candidates were already in the bank.
3. **Bolt E4B is degraded and was the first fallback.** It sat second in the default vocabulary chain. Every Super
   VL failure fell through to Bolt, which failed (5 of 5 calls in Job 1). In Job 2 its 400 was classified as
   `bad_request`. The engine then treated the whole batch as a configuration error and ended the job as
   **`provider_configuration`** after 104 candidates.
4. **Failed calls cost real tokens.** Malformed or truncated answers are billed in full. 52% of Job 1's tokens
   (56,701 of 109,617) went to failed calls.

The fix keeps every safety limit and adds:
* **Progress-aware continuation.** The 5× budget becomes a checkpoint. Past it, the run continues only while recent
  batches still find new words (at least 5%), up to a hard ceiling.
* **Complete exclusion lists.** Focus groups are split by prefix until every bank word in the focus fits in the list.
* **A Bolt quarantine for `vocabulary_generation` only.**
* **Correct classification of a fallback model's rejection.** That model is skipped for the run instead of ending
  the job.
* **Smaller batches after a truncated or timed-out call.**

All of this is covered by 24 new regression tests with mocked providers.

## Evidence used

These are the production screenshots the owner provided. No other job data exists in the repository, and none was
invented.

| | Job 1 | Job 2 | Job 3 (target 250) |
|---|---|---|---|
| Requested | 50 | 100 | 250 |
| Candidates | 250 | 104 | no record available |
| New unique words | 25 | 14 | partial (screenshot only) |
| Duplicates (in bank / in job / inflection) | 225 (202 / 23 / 0) | 90 (89 / 1 / –) | – |
| Batches / retries | 12 / 2 | 5 / 0 | – |
| Tokens (failed calls) | 109,617 (56,701) | 19,193 (4,429) | – |
| Model calls (failed) | Super VL 14 (5), Inkling 5 (4), Bolt 5 (5), Lightning 4 (2) | Super VL 6 (1), Bolt 1 (1) | – |
| Stop reason | `candidate_budget_exhausted` | `provider_configuration` (`bad_request`) | – |

No record of the third job (target 250) exists in the repository. Job records live in the production AI state,
which was not read.

## Root causes, in code

### 1. Candidate budget (`backend/vocab_generation.py`, `_run_claimed`)

```
budget = max(cfg.min_candidate_budget, ceil(remaining0 * cfg.candidate_factor))   # 60, 5.0
if run_candidates >= budget: finish(R_BUDGET)
```

* **Job 1:** `max(60, 50 × 5) = 250`. The job stopped at exactly 250 candidates. Over 12 batches of up to 20
  (`max_batch_size`; the yield-based sizing is floored at 20% by `min_yield`), it found 25 new words, a 10% yield.
* **A 500-word request** gets 2,500 candidates. At 20 per batch that is 125 batches, the "100+ batches" seen before. It
  worked while the yield stayed at or above 20%. At 10% the same job needs 5,000 candidates and stops at 2,500 with
  about 250 words.
* **History.**
  * Before `f3bb76d` the loop stopped after 8 batches (`max_batches = 8`; see `docs/product/VOCAB_GENERATION_FIX.md`).
  * `f3bb76d` (2026-12-10) introduced `candidate_factor = 5`, `min_candidate_budget = 60`, `max_batches_per_run =
    150`, `max_runtime_s = 3600` and the 200-word exclusion list.
  * The later changes touching generation, `9c0426a` and `a8ce067` (token accounting, idempotency), `c9bb202` (H-1
    budget ledger) and `67d3f3f` (diagnostics), did not change these limits.

  `git log -S candidate_factor` shows only `f3bb76d`.
* **So there is no single "bad commit".** The 5× factor was a hard ceiling built on an implicit 20% yield assumption.
  It became binding as the bank grew and duplicates rose. The safety limits themselves were legitimate and are kept.

### 2. Duplicate-heavy output (`build_exclusions`, `needs_letter_focus`, `LETTER_GROUPS`)

* Exclusions are sent in the prompt before generation. Deduplication happens after generation, in
  `BatchPersister.persist`, and is deterministic:
  * `normalize_headword` (case and whitespace);
  * the in-job `SeenKeys`;
  * the bank index;
  * the conservative same-part-of-speech inflection check;
  * accent variants;
  * canonical-id collisions;
  * a fresh id lookup per batch.

  Duplicate counts are exact per category. None of that was wrong.
* **The prompt-side list was the gap.** It held 200 words and 3,000 characters: the job's newest 100 keys, then a
  random sample of the relevant bank slice.
  * When the slice exceeds 100 words, the batch is focused on one of 11 fixed letter groups.
  * In an English bank the large groups (`s` about 11%, `c` about 9.5%, `p` about 8%) quickly exceed what the list can
    carry.
  * With a 3,000-word relevant slice, group `s` alone is about 330 words, and only about 100 of them fit.
  * The model's most likely words for that letter are exactly the common ones, mostly in the bank and mostly not in
    the list.
* **Simulation.** A deterministic model that proposes the commonest fitting words not in its avoid list, and ignores
  the instruction 40% of the time, reproduces Job 1 under the old engine. Bank of 3,000 words, request 50: 250
  candidates, 21 new, 92% duplicates, 13 batches, `candidate_budget_exhausted`
  (`test_job1_50_words_duplicate_heavy_old_behaviour_stops_at_250_candidates`).

### 3. Provider failures

| Model | Observed | Classification | Cause | Handling now |
|---|---|---|---|---|
| Bolt E4B (`nvidia/nemotron-3.5-bolt-e4b`) | 5/5 failed (Job 1), 1/1 failed (Job 2) | `model_degraded` (HTTP 400 "DEGRADED function cannot be invoked"), and in Job 2 `bad_request` | Provider-side: NVIDIA's hosted function is degraded (probe run 49132043792, 3 of 3 calls). Job 2's 400 did not match the degraded pattern. Its body is not recorded, and its tokens (0) are consistent with a request refused before inference. | Quarantined for `vocabulary_generation` (below). An **external blocker**: nothing in Vocabist can make the hosted function serve. |
| Super VL | 5/14 failed (Job 1), 1/6 (Job 2) | `malformed_output` | Job 2's 4,429 failed-call tokens match one cut-off or unparsable answer at `max_tokens` 3,500 plus a ~0.9k prompt. The body of a malformed answer is not stored, so truncation (`finish_reason=length`) cannot be told apart from bad JSON. | Fallback as before. After a malformed or timed-out batch the next batch is halved, then regrows by 5 per success. Tokens are counted as failed-call tokens. |
| Inkling 2 Mini | 4/5 failed (Job 1) | `timeout` | The registry gives it a 60 s timeout and a 6,000-token output floor (`min_output_tokens`, from the Phase 1 closure run). Reasoning plus 6,000 output tokens can exceed 60 s. The median measured call was 13 s on 12 calls. | Unchanged. Raising the timeout is not supported by measured evidence. The breaker and fallback handle it, and the smaller batch after a timeout helps. Listed under limitations. |
| Lightning | 2/4 failed (Job 1) | `malformed_output` | Known: 6 of 12 Phase 1 calls returned unusable JSON. It is the last fallback. | Unchanged. |

**Bolt's calls stopped at 5.** The circuit breaker's default threshold is 5 (`AI_CIRCUIT_THRESHOLD`), so Bolt was
skipped only after its 5th consecutive failure. Bolt failures cost 0 tokens because degraded calls are released.

**Job 2's stop, step by step:**
1. Super VL failed with `malformed_output`, which can fall back.
2. Bolt answered 400 `bad_request`. `bad_request` cannot fall back, so the gateway stopped the chain and raised
   `NoModelAvailable` with attempts `[super-vl: malformed_output, bolt: bad_request]`.
3. `classify_error` looked only at the **last** attempt (`reasons[-1] == "bad_request"`). It declared the batch fatal,
   and the job ended as `provider_configuration` even though the primary model had accepted the request in 5 earlier
   batches.

### 4. Budget accounting

* **Failed-call tokens are real, not double counted.** `account_calls` adds every model call of a batch exactly once,
  from the gateway's per-call list (`GatewayResult.calls` / `NoModelAvailable.calls`).
  * Malformed or cut-off answers carry the provider's reported usage (billed).
  * Timeouts carry only a prompt estimate, flagged `estimated`.
  * Degraded, bad-request and rate-limited calls cost 0.
  * Each fallback attempt reserves its own budget once in the daily ledger (`ai/budget.py`). It is settled, released
    (refused before inference) or charged in full when uncertain (timeouts, by design).
* **Both ledgers apply to a job.** The job's token budget (2,000,000 per job) and the daily per-task ledger
  (`AI_TOKEN_BUDGET_VOCABULARY_GENERATION`, unset by default) do not conflict. Neither caused the observed stops.
* **The two ledgers record timeouts differently.** For a timeout, the daily ledger charges the full reservation
  (prompt + `max_tokens`, at least 6,000 for Inkling), while the job records the prompt estimate. That is
  conservative by design, because the provider may have billed. It does mean the AI Budgets panel shows more than the
  job's token counter when timeouts occur.
* Test 12 checks that every reservation of a three-model fallback is finished exactly once (`reserved_now == 0`).

**Cost per accepted word** (tokens; the NVIDIA endpoints have no per-token price, `ai/pricing.py`):

| | Job 1 | Job 2 |
|---|---|---|
| Tokens per new word | 109,617 / 25 = **4,385** | 19,193 / 14 = **1,371** |
| Of which successful calls only | 52,916 / 25 = 2,117 | 14,764 / 14 = 1,055 |
| Share spent on failed calls | 51.7% | 23.1% |
| Tokens per candidate (successful calls) | 212 | 142 |

Job 1's cost per word is three times Job 2's. Half comes from the 10% yield (each word costs 10 candidates) and half
from failed calls.

### 5. Completion and resume

These were already correct, and they are kept:
* `final_status` gives COMPLETED only when `valid_count ≥ requested`.
* `prepare_resume` continues the same job, with its `seen_keys`, word ids and counters.
* The new run's budget is computed from what remains.
* Pending ids are adopted after a crash.
* Reservations are per call, never per job.

New: the per-run model exclusions (`excluded_models`) are cleared on resume, so a temporary provider outage never
poisons a job. Tests 15 and 16 check resume without duplication and the status rules.

## Changes

| File | Change |
|---|---|
| `backend/vocab_generation.py` | See the list below. |
| `backend/ai/router.py` | See the list below. |
| `backend/ai/gateway.py` | `run_chat(..., exclude_models=[...])` skips the listed models for one request (filtered after `resolve_chain`). |
| `backend/ai/tasks/vocabulary.py`, `ai/prompts.py`, `ai/jobs.py` | Pass `initial_prefixes` (prompt: "every headword starts with one of these beginnings") and `exclude_models` through. |
| `backend/admin_routes.py` | `GET /ai/models` reports `quarantined_tasks` per model, with the reason. |
| `backend/tools/ai_gateway_smoke.py` | Stops exercising Bolt for vocabulary generation. |
| Tests | `tests/test_vocab_generation_regression.py` (new, 24 tests). Existing tests updated where they encoded Bolt in the vocabulary chain, or the old stop-at-5× rule. |

Changes in `backend/vocab_generation.py`:
* Progress-aware continuation: `max_candidate_factor 25`, `max_candidates_per_run 4000`, `continue_window_batches 5`,
  `min_continue_yield 0.05`, each with its environment override.
* `focus_groups` / `_split` (prefix focus groups).
* `build_exclusions(prefixes=...)`: the complete in-focus bank slice first.
* `classify_error`:
  * `model_degraded` is transient;
  * a `bad_request` is fatal only when the **primary** model rejected the request.
* Per-run exclusion of models that answered `bad_request` or `model_degraded`.
* An `exhausted` stop (every model of the route skipped), reported as `provider_unavailable`.
* Batch halving after malformed or timed-out output.
* `excluded_models` is cleared on resume.
* Accurate `stop_detail` texts.

Changes in `backend/ai/router.py`:
* `TASK_QUARANTINE` and `quarantined()`.
* `resolve_chain` drops quarantined models, even an admin override or `prefer_model`.
* `validate_chain` refuses them.
* `routing_view` reports `quarantined_models` and a warning.
* The vocabulary default chain became Super VL → Inkling 2 Mini → Lightning. The routing experiment later in this PR
  changed it to Inkling 2 Mini → Lightning → Super VL (`PR13_FINAL_RELEASE_READINESS.md`).

### Progress-aware continuation

Each run has three candidate limits:
* **Soft checkpoint:** `max(60, remaining × 5)`, the old budget.
* **Hard ceiling:** `min(4000, max(checkpoint, remaining × 25))`.
* **Continuation condition:** between the two, a new batch is allowed only while the last 5 successful batches yielded
  at least 5% new words.

The job stops as `candidate_budget_exhausted` in two cases, each with a detail that names the yield, the checkpoint or
the ceiling and the words still missing:
* at the checkpoint, if the yield is below 5%;
* at the hard ceiling.

Everything else stays bounded by its own limit:

| Limit | Value |
|---|---|
| Batches per run | 150 |
| Run time | 3,600 s |
| Tokens per job | 2,000,000 |
| Cost per job | optional |
| Consecutive failed batches | 4 |
| Consecutive zero-yield batches | 4 (with focus: 2 × the number of focus groups) |
| Resumes | 5 |

No loop is unbounded.

### Complete exclusions

`focus_groups` keeps each of the 11 letter groups when its bank slice fits in the bank half of the list (100 words).
Otherwise it splits the group into single letters, then into runs of 2- and 3-letter prefixes, each slice at most 100
words. The batch asks for words with those beginnings, and the list contains every bank word with them, plus the
job's own words. The split is deterministic. With a small bank it is exactly the old grouping. `saturated` still ends
the job when every group has been tried twice without a new word.

Test 13 checks that each group's bank slice is fully contained in its exclusion list and that the groups cover the
whole slice. On the simulated 3,000-word bank, the duplicate rate for a 100-word request fell from 82% (old) to 44%
(new). The remaining duplicates are the model ignoring the instruction.

### Bolt quarantine

* `router.TASK_QUARANTINE = {vocabulary_generation: {nemotron-bolt: <reason>}}`. The reason cites the degraded HTTP
  400, the probe run and the two jobs.
* **No automatic path can route Bolt to this task.** Default chain, saved admin override and `prefer_model` all pass
  through `resolve_chain`, which drops it.
* **An admin cannot save it into the chain.** `validate_chain` refuses it, and so does the settings import, which uses
  the same rules.
* **Diagnostics show the reason.** `/ai/routing` shows `quarantined_models` and a warning; `/ai/models` shows
  `quarantined_tasks` for Bolt.
* **Bolt is not deleted or disabled.** Enrichment, classification, translation, coach, practice and content review
  keep their chains (test 7).
* Bolt is not retried on a degraded answer (`ModelDegraded` is not in the gateway's retry set), and its calls are
  released in the budget ledger.

**Reactivating Bolt** is a reviewed code change, removing its entry from `TASK_QUARANTINE`, made only after all of
these:
1. The hosted endpoint answers the minimal probe with HTTP 200 (the compatibility probe,
   `tools/ai_model_compat_probe.py --parts bolt`).
2. A pinned structured vocabulary generation succeeds with valid entries (`tools/ai_gateway_smoke.py` with Bolt pinned).
3. Both pass on at least 3 consecutive runs on different days.
4. The decision, with the run ids, is written into this document and the registry note.

## Recommended configuration

The defaults below are what the branch ships. No environment change is needed.

| Target | Checkpoint / hard candidate limit per run | At 25% yield | At 10% yield | Expected outcome |
|---|---|---|---|---|
| 50 | 250 / 1,250 | ~200 candidates, ~10 batches | ~500, ~25 batches | one run |
| 100 | 500 / 2,500 | ~400, ~20 batches | ~1,000, ~50 batches | one run |
| 250 | 1,250 / 4,000 | ~1,000, ~50 batches | ~2,500, ~125 batches | one run |
| 500 | 2,500 / 4,000 | ~2,000, ~100 batches | 5,000 needed: stops at 150 batches / about 300 words | 1 run at 25%, 2 runs (one Resume) at 10% |

Notes:
* **Tokens.** One batch of 20 standard entries is about 5–6k tokens, including a ~200-word exclusion list (about 1k
  prompt tokens). So 150 batches is about 0.8–0.9M tokens, below the 2M job budget. If a daily
  `AI_TOKEN_BUDGET_VOCABULARY_GENERATION` is set, it must cover that, with timeouts charged at their full reservation.
* **Run time.** At a 13–15 s median call, 150 batches take about 35–40 minutes, within the 60-minute run limit.
* **500 words at a low yield.** Prefer a Resume over raising `VOCAB_GEN_MAX_BATCHES`. Every run then rechecks the
  yield, and its stop reason shows whether the model has run dry for these settings.
* **Narrower settings saturate quickly in a large bank**, for example A1 nouns. A broader level or part of speech
  yields more new words per token.

## Test results

* Local (Python 3.11, no pydantic): `tests/test_vocab_generation.py` + `tests/test_vocab_generation_regression.py`
  + `tests/test_generation_durability.py` gave 125 passed, 21 skipped. The skipped tests need FastAPI or pydantic and
  run in CI.
* CI, backend tests at `2ae6c77`, [run 49239616380](https://github.com/vocabl/Vocabist/actions/runs/49239616380): **1,668 passed**, 0 failed, 0 skipped. That includes the 24 new tests and the router, gateway and admin tests that need pydantic or FastAPI. Secret scan passed.

Required scenarios and their tests in `test_vocab_generation_regression.py`:

| # | Scenario | Test |
|---|---|---|
| 1 | 50 words, duplicate-heavy | `test_1_…`, plus the old-behaviour reproduction |
| 2 | 100 words, duplicate-heavy | `test_2_…` (old vs new duplicate rate) |
| 3 | 500 words | `test_3_…` |
| 4 | Beyond 5 batches | `test_4_…` |
| 5 | Safety limits | `test_5_…` (batch, token and candidate limits) |
| 6 | Bolt never selected for vocabulary generation | `test_6_…` (default chain, override, `prefer_model`, validation, view) |
| 7 | Bolt kept for other tasks | `test_7_…` |
| 8 | `bad_request` | `test_8_…` (fallback rejection), `test_18_…` (primary rejection) |
| 9 | Degraded model | `test_9_…`, `test_9b_…` |
| 10 | Malformed output | `test_10_…` |
| 11 | Timeout and fallback | `test_11_…` |
| 12 | Reservations | `test_12_…` |
| 13 | Bank exclusion | `test_13_…`, `test_13b_…` |
| 14 | In-job exclusion | `test_14_…` |
| 15, 16 | Resume and status | `test_15_16_…` |
| 17 | `candidate_budget_exhausted` | `test_17_…` |
| 18 | `provider_configuration` | `test_18_…` |
| 19 | Determinism | `test_19_…` |
| 20 | Limits | `test_20_…` |

## Limitations

* **The simulated model is a model of the mechanism, not of NVIDIA's models.** The improvement in real jobs has to be
  confirmed on staging. The same is true of the duplicate-rate figures: real models may ignore prefix constraints more
  or less often.
* **Prefix focus constrains initial letters more tightly in a large bank,** for example "co", "cr". Reviewers may see
  batches clustered by beginning, as with the old letter focus.
* **Inkling 2 Mini timeouts and Super VL malformed output are not fixed at the source.** No live evidence was
  collected for a timeout or `max_tokens` change, and none was guessed. The circuit breaker, fallback and batch
  halving limit the waste.
* **Job 2's Bolt 400 body was not stored.** That `bad_request` is attributed to the degraded hosted function by
  circumstance: the same model, the same period, 0 tokens, every other Bolt call degraded. Either way it is now
  isolated to Bolt and Bolt is quarantined.
* **Job records are not reconciled.** The jobs were read from screenshots, and the production job records were not
  accessed.
