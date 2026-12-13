# Retrieval Quality Experiment (Phase 1): Embed 1B vs Embed 1B + Rerank 1B vs Embed 1B + Rerank 8B

Status: experiment complete, nothing deployed. Branch `experiment/retrieval-rerank`, based on `main` at `6e56fcd`
(the commit production runs). Raw results are in `backend/benchmarks/retrieval/results/`.

## Decision

Neither reranker should go into production search now.

* **Rerank 1B: rejected.** It makes no measurable difference on the candidates production retrieves. On the
  description queries the MRR change is +0.002 (95% CI −0.037 to +0.042), with 5 queries better, 4 worse and 55
  unchanged. On the full set it is +0.013 (CI −0.010 to +0.038). It is fast (HTTP p50 153–313 ms), but it does not
  improve relevance.
* **Rerank 8B: the relevance gain is real and repeatable, but latency and reliability block production use today.**
  On production candidates the description-set MRR rises from 0.732 to 0.812 (+0.081, CI +0.028 to +0.140; 10
  better, 1 worse) and recall@1 rises from 0.656 to 0.781. The result is the same in two runs 20 minutes apart.
  The hosted endpoint was slow in both runs:
  * HTTP p50 was 102 ms in one run and 527 ms in the other.
  * p95 was 4.5 s and 7.1 s, and the slowest call took 13.6 s.
  * 4 of 252 Rerank 8B calls in run 3 did not answer within 15 s.

  With a 1.5 s timeout, which a search box needs, 25 of 108 reranked searches (23%) would fall back to today's
  order. The
  gain served would shrink to +0.056 MRR, and every semantic search would wait about 0.5 s longer at p50 and up
  to 1.5 s longer at p95.
* **The largest gain does not need a reranker.** Production's similarity floor removed the correct word from the
  result list in 10 of 64 description queries and 22 of 60 cloze queries. Removing the floor alone raises MRR by
  +0.073 (CI +0.043 to +0.110). It costs no model call and adds no latency. The floor has a purpose, though: it
  stops unrelated words from being shown, and this experiment does not measure that side.

Recommended next step: run a floor recalibration study for description-mode queries that measures both missed
targets and unrelated words shown. Then, only if Rerank 8B is still wanted, run it in shadow mode (computed, logged,
not served) on staging to measure real latency before any user sees it. See
[Proposed integration](#proposed-integration-design-not-implemented).

## What was compared

| Config | What runs | Candidates |
|---|---|---|
| **A** | Production search, unchanged: `hybrid_search(repo, query, limit=20)` | up to 20, production floor |
| **B** | A's list reordered by `nemotron-rerank-1b` | exactly A's list |
| **C** | A's list reordered by `nemotron-rerank-8b` | exactly A's list |
| A20 (supplementary) | The same SQL function and query vector, top 20 by cosine, **no floor**, semantic stage only | always 20 |
| B20 / C20 (supplementary) | A20's list reordered by Rerank 1B / 8B | exactly A20's list |

The supplementary arms were added after run 1 showed that production returns only 3.9 candidates per query on
average (16 of 124 queries return none), so A/B/C leave a reranker little to reorder. The supplementary arms reuse
the query vector and make no extra embedding call. Embed 8B is not used anywhere, and embedding spaces are never
mixed.

## The production pipeline that was reproduced

Traced from `GET /search/hybrid` (`backend/server.py`) to `ai.tasks.semantic_search.hybrid_search`:

1. **Exact stage.** `repo.list_words(query, …)`: published words whose headword or `simple_definition` contains the
   text (`ILIKE '%term%'`, `postgrest_search_term`), scored 1.0 (exact headword), 0.9 (prefix) or 0.7 (text).
2. **Semantic stage** (queries of 3+ characters). `embed_query` → `gateway.run_embedding([q], input_type="query")`
   on the routed model `nemotron-embed-v2` (Nemotron 3.5 Embed 1B, 2048 dimensions, single-model chain), then
   `repo.semantic_search` → SQL function `public.match_word_embeddings` (migration 009). The call uses
   `match_threshold = ai.dedup.search_floor(model, version, query)` and `match_count = 20`.
3. **Floors** by query shape (`ai/dedup.py`): headword (1 token) 0.30, description (2–8 tokens) 0.25, sentence (9+
   tokens) 0.14.
4. **Merge.** Semantic score `0.3 + 0.35 × similarity`, so exact or text matches always rank above semantic ones.
   Results are cut to `limit`.
5. **Passages.** `generate_embeddings_for_words` embeds `build_embedding_text(word)` (headword, definition, meaning,
   part of speech, `example`, level, topic, synonyms, antonyms, related, word family, exams) with
   `input_type="passage"`, stored as `nvidia/nemotron-3.5-embed-1b` / `v2`.

The experiment calls these functions directly: `hybrid_search`, `generate_embeddings_for_words`,
`build_embedding_text`, `search_floor`, the real gateway, registry, NVIDIA adapter, budget ledger and breaker. It
also runs the real SQL function on PostgreSQL with pgvector, after applying the repository's migrations 001–024.

A small adapter (`ExperimentRepo` in the tool) provides the repository methods those functions call:
* `semantic_search` mirrors `SupabaseRepository.semantic_search` (RPC, fetch rows, cefr filter, sort by similarity).
* `list_words` mirrors the PostgREST filter in SQL.
* Word content comes from the corpus that was inserted and embedded.

Reranking uses `ai.tasks.rerank.rerank_candidates`, which calls `gateway.run_rerank`, which calls the validated
endpoint `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-{1b,8b}/reranking`. Each passage is
the same `build_embedding_text` string that was embedded.

## Isolation: production untouched

* No deploy, no merge, and no change to routing, model enablement, budgets, the Auto-Pinger or the embedding
  identity. No migration was added. `hybrid_search` does not call the reranker, and a test enforces this.
* Database: a throwaway `pgvector/pgvector:pg16` service container on the GitHub runner. The tool refuses any DSN
  whose host is not `localhost`/`127.0.0.1`/`::1`, and refuses a database whose `public.words` table already holds
  rows.
* AI state: a temporary directory in local mode. The tool refuses to run when `RENDER`/`K_SERVICE` is set or
  `AI_STATE_BACKEND=database`. The two rerank models are enabled only in that temporary state.
* Data: the curated library committed in this repository. No customer data and no production rows.
* Credentials: only the repository secret `NVIDIA_API_KEY` (the CI key). The adapter sends it only in the
  Authorization header. The workflow fails if the key string appears in any output file. The call log stores the
  URL path, model id, input count, status, latency and reported usage, but no text and no headers.
* Bounds: every provider request, including gateway retries, passes a meter with a hard cap (760) and pacing (36
  per minute). The runs made 389 and 637 requests.

## Dataset

**Corpus:** 271 words, the first occurrence of each normalised headword in `content_batches` (A1_A2, B1, B2,
C1_C2) and `seed_data`. All 271 passages were embedded: 9 calls of up to 32 passages, 12,553 tokens.

Two query sets, 124 queries in total, each with exactly one relevant word (binary judgements):

| Set | n | Built from | Leak control |
|---|---|---|---|
| **S2 descriptions** (primary) | 64 | Hand-written learner-style paraphrases, one per word of a deterministic sample of 64 words (`random.Random(11)`), in `backend/benchmarks/retrieval/description_queries.json`. Written before any reranker result was seen. | Neither the headword nor any content word of the target's `simple_definition` appears in the query, including inflections and derivations (`answer_leak.mention`). The tool and a test enforce this. |
| **S1 cloze** (secondary) | 60 | The target's `easy_example` with the headword blanked (`___`). Only sentences that differ from `example` (the embedded passage contains `example`) and keep 4+ words after blanking (85 of 271 qualify). Deterministic sample (`random.Random(5)`). | The blanked text no longer mentions the headword in any form. |

Query modes (production `search_mode`, which counts `___` as a token): 109 description-mode queries (floor 0.25)
and 15 sentence-mode queries (floor 0.14).

The cloze set is hard and noisy by design. Most easy examples are short and fit several words ("I don't have a
___."). It is a stress test, not the main decision set.

**Note on earlier numbers.** The Phase 1 benchmark (`tools/ai_model_benchmark.py`) and the PR #10 compatibility
probe built their retrieval queries with `re.sub(re.escape(m), "___", example)`, where `m` is the *return value* of
`answer_leak.mention`, the label `"exact"`/`"variant"`, not the matched word. All 60 of those queries still contain
the headword. That inflated their absolute MRRs (0.807 / 0.944), so those figures should not be compared with this
experiment. The registry notes that quote them are unchanged in this branch.

## Method

* **Metrics** (binary relevance, single target, cutoff = the returned list): Recall@k, Precision@k, NDCG@k (IDCG =
  1), MRR, and candidate recall@20, which is the ceiling a reranker cannot exceed. With one relevant word,
  Precision@k ≤ 1/k, so P@5 ≤ 0.2 and P@10 ≤ 0.1. Precision adds nothing beyond recall here and is reported only
  for completeness.
* **Statistics.** 95% percentile bootstrap intervals: 2,000 resamples for a configuration's mean, and paired
  bootstrap with 10,000 resamples (seed 7) for differences. Wins, ties and losses are counted per query on
  reciprocal rank.
* **Order effects.** B and C alternate which reranker is called first on each query.
* **Latency.** Query embedding is the HTTP time of the embedding request. RPC and exact-stage times are measured in
  the adapter. Rerank time is the `rerank_candidates` wall time. End-to-end is `hybrid_search` wall time plus rerank
  time. The meter's pacing sleep is subtracted. In run 1 it was not subtracted from wall times (fixed in run 3), so
  run 1 latencies are quoted from the per-request HTTP log only.
* **Rerank timeout** was 15 s, generous on purpose, so the full latency distribution is visible. Shorter budgets
  are evaluated afterwards from the measured times (`analyze`). A call slower than the budget is counted as served
  in A's order after waiting for the budget.
* **Repeatability.** Two signals:
  * Within a run, the first 20 queries are reranked again by each model with the same candidates.
  * Across runs, run 1 and run 3 are compared query by query.

## Runs

| Run | Workflow run | Requests | Notes |
|---|---|---|---|
| 1 | [49137360794](https://github.com/vocabl/Vocabist/actions/runs/49137360794) | 389 | A/B/C. HTTP latencies valid; wall-clock latencies include the meter's pacing sleep |
| 2 | [49138940867](https://github.com/vocabl/Vocabist/actions/runs/49138940867) | (crashed) | A Rerank 8B call hit the 15 s timeout and the tool's bookkeeping crashed (fixed, with a regression test). No results |
| 3 | [49140698109](https://github.com/vocabl/Vocabist/actions/runs/49140698109) | 637 | A/B/C + A20/B20/C20, corrected latencies. **Primary run** |

Quality numbers below are from run 3. Run 1 gives the same values for A and B and nearly the same for C (see
[Repeatability](#repeatability)).

## Results: relevance

### S2 descriptions (n = 64), primary

| Config | MRR (95% CI) | R@1 | R@5 | R@10 | NDCG@5 | NDCG@10 | P@5 | P@10 | Candidate R@20 |
|---|---|---|---|---|---|---|---|---|---|
| A  Embed 1B (production) | 0.732 (0.633–0.830) | 0.656 | 0.812 | 0.828 | 0.750 | 0.755 | 0.163 | 0.083 | 0.844 |
| B  + Rerank 1B | 0.733 (0.634–0.826) | 0.641 | 0.844 | 0.844 | 0.762 | 0.762 | 0.169 | 0.084 | 0.844 |
| C  + Rerank 8B | **0.812** (0.719–0.898) | **0.781** | 0.844 | 0.844 | 0.821 | 0.821 | 0.169 | 0.084 | 0.844 |
| A20 no floor | 0.804 (0.726–0.876) | 0.688 | 0.953 | 0.984 | 0.838 | 0.848 | 0.191 | 0.098 | 1.000 |
| B20 no floor + Rerank 1B | 0.823 (0.748–0.893) | 0.703 | 0.969 | 1.000 | 0.857 | 0.867 | 0.194 | 0.100 | 1.000 |
| C20 no floor + Rerank 8B | **0.961** (0.922–0.992) | **0.922** | 1.000 | 1.000 | 0.971 | 0.971 | 0.200 | 0.100 | 1.000 |

| Paired difference | ΔMRR (95% CI) | better / same / worse | ΔNDCG@10 (95% CI) | ΔR@1 (95% CI) |
|---|---|---|---|---|
| B − A | +0.002 (−0.037, +0.042) | 5 / 55 / 4 | +0.007 (−0.024, +0.039) | −0.016 (−0.078, +0.047) |
| C − A | **+0.081 (+0.028, +0.140)** | 10 / 53 / 1 | +0.066 (+0.024, +0.113) | +0.125 (+0.031, +0.219) |
| C − B | +0.079 (+0.035, +0.129) | 10 / 54 / 0 | +0.059 (+0.026, +0.096) | +0.141 (+0.063, +0.234) |
| A20 − A (floor removed) | +0.073 (+0.027, +0.127) | 10 / 54 / 0 | | |
| B20 − A20 | +0.019 (−0.032, +0.073) | 10 / 46 / 8 | +0.019 (−0.021, +0.062) | +0.016 (−0.078, +0.109) |
| C20 − A20 | **+0.157 (+0.089, +0.229)** | 18 / 45 / 1 | +0.123 (+0.070, +0.180) | +0.234 (+0.125, +0.344) |
| C20 − A | +0.229 (+0.136, +0.327) | 20 / 43 / 1 | +0.216 (+0.127, +0.310) | +0.266 (+0.156, +0.391) |

### S1 cloze (n = 60), secondary

| Config | MRR (95% CI) | R@1 | R@5 | R@10 | NDCG@10 | Candidate R@20 |
|---|---|---|---|---|---|---|
| A | 0.067 (0.023–0.122) | 0.033 | 0.133 | 0.150 | 0.087 | 0.150 |
| B | 0.092 (0.033–0.158) | 0.050 | 0.150 | 0.150 | 0.107 | 0.150 |
| C | 0.133 (0.058–0.217) | 0.117 | 0.150 | 0.150 | 0.138 | 0.150 |
| A20 | 0.142 (0.088–0.207) | 0.050 | 0.267 | 0.333 | 0.178 | 0.517 |
| B20 | 0.176 (0.111–0.250) | 0.067 | 0.317 | 0.400 | 0.223 | 0.517 |
| C20 | 0.433 (0.318–0.553) | 0.383 | 0.517 | 0.517 | 0.454 | 0.517 |

Paired ΔMRR on the cloze set:
* B − A: +0.025 (CI +0.002, +0.055).
* C − A: +0.066 (CI +0.014, +0.126).
* C20 − A20: +0.291 (CI +0.196, +0.388).
* A20 − A: +0.075 (CI +0.039, +0.121).

The floor removes the target in 22 of 60 cloze queries. Short example sentences score below 0.25 against the
passages.

### Both sets (n = 124)

| Config | MRR | R@1 | R@5 | NDCG@10 | Candidate R@20 |
|---|---|---|---|---|---|
| A | 0.410 | 0.355 | 0.484 | 0.432 | 0.508 |
| B | 0.423 | 0.355 | 0.508 | 0.445 | 0.508 |
| C | 0.484 | 0.460 | 0.508 | 0.490 | 0.508 |
| A20 | 0.484 | 0.379 | 0.621 | 0.524 | 0.766 |
| C20 | 0.706 | 0.661 | 0.766 | 0.721 | 0.766 |

Paired ΔMRR on both sets:
* B − A: +0.013 (CI −0.010, +0.038), 10 better / 109 same / 5 worse.
* C − A: +0.074 (CI +0.036, +0.116), 17 / 105 / 2.
* C20 − A20: +0.222 (CI +0.161, +0.283), 46 / 76 / 2.

**By query mode** (all queries, MRR):

| Mode | n | A | B | C | A20 | B20 | C20 |
|---|---|---|---|---|---|---|---|
| description | 109 | 0.363 | 0.370 | 0.417 | 0.447 | 0.469 | 0.670 |
| sentence | 15 | 0.755 | 0.806 | 0.967 | 0.755 | 0.806 | 0.967 |

The sentence floor (0.14) never removed a target, so A equals A20 for sentence mode.

## Results: latency, reliability, tokens, cost

HTTP time per provider request, taken from the call log (ms):

| Request | Run 1 p50 / p90 / p95 / max | Run 3 p50 / p90 / p95 / max |
|---|---|---|
| Embed 1B query (1 input) | 94 / 146 / 166 / 182 | 258 / 285 / 298 / 379 |
| Rerank 1B, production candidates (mean 4.5 passages) | 153 / 208 / 229 / 1,140 | 313 / 450 / 669 / 3,238 |
| Rerank 8B, production candidates | 102 / 1,331 / 4,456 / 11,624 | 527 / 3,388 / 7,071 / 13,554 |
| Rerank 1B, 20 passages (B20) | n/a | 319 / 434 / 627 / 4,565 |
| Rerank 8B, 20 passages (C20) | n/a | 481 / 3,901 / 7,457 / 10,494 |

End-to-end per search in run 3 (ms, pacing excluded):

| Config | p50 | p90 | p95 | max |
|---|---|---|---|---|
| A (embed + RPC + exact + merge) | 263 | 292 | 304 | 440 |
| B | 575 | 708 | 857 | 3,509 |
| C | 695 | 3,154 | 7,324 | 13,871 |

Local stages are negligible:
* RPC on 271 vectors: p50 2.7 ms.
* Exact stage: 1.1 ms.

Supabase over the network will be slower than this local database, but the same for every configuration.

**Errors and timeouts.**
* A: no embedding errors in either run, 0 of 248 query embeddings.
* Rerank 1B: 0 errors in 380 calls (128 in run 1, 252 in run 3).
* Rerank 8B:
  * run 1: 0 errors in 128 calls;
  * run 3: 4 of 252 calls did not answer within 15 s (1 in C, 1 in C20, 2 in the repeat pass). Each one fell back
    to A's order, as designed.
* No HTTP error status was returned in either run.

**Over a timeout budget**, rerank calls slower than each budget (run 3):

| Budget | Rerank 1B (n=108) | Rerank 8B (n=107) | Rerank 1B, 20 passages (n=124) | Rerank 8B, 20 passages (n=123) |
|---|---|---|---|---|
| 500 ms | 7 | 58 | 8 | 56 |
| 1,000 ms | 3 | 34 | 1 | 33 |
| 1,500 ms | 3 | 24 | 1 | 26 |
| 2,000 ms | 2 | 20 | 1 | 20 |
| 3,000 ms | 1 | 11 | 1 | 16 |

**What a timeout budget would serve**, with the reranked order if the call finishes in time and otherwise A's order
after waiting for the budget (run 3, `analyze`):

| Served config | Set | MRR | ΔMRR vs A (95% CI) | fallbacks | e2e p50 / p95 ms |
|---|---|---|---|---|---|
| C, no budget | descriptions | 0.812 | +0.081 (+0.028, +0.140) | 0 | 787 / 8,885 |
| C, 1.5 s | descriptions | 0.791 | +0.060 (+0.014, +0.109) | 16 | 787 / 1,779 |
| C, 1.0 s | descriptions | 0.783 | +0.052 (+0.008, +0.100) | 23 | 787 / 1,281 |
| C20, 1.5 s | descriptions | 0.867 | +0.135 (+0.060, +0.217) | 16 | 796 / 1,774 |
| C, 1.5 s | all | 0.467 | +0.056 (+0.023, +0.093) | 25 | 695 / 1,779 |
| C20, 1.5 s | all | 0.622 | +0.212 (+0.143, +0.281) | 27 | 749 / 1,774 |
| B, 1.5 s | all | 0.423 | +0.013 (−0.010, +0.038) | 3 | 575 / 857 |

**Tokens** (provider-reported, run 3):
* Passage embedding: 12,553 tokens in total.
* Query embedding: about 9 tokens per query.
* Rerank on production candidates: about 246 tokens per call, the same for 1B and 8B.
* Rerank on 20 passages: about 1,083 tokens per call.

**Cost: not reported.** `ai/pricing.py` has no verified price for any of these models. The NVIDIA API Catalog
endpoints are rate limited, not billed per token, and `pricing.estimate_cost` returns "unavailable" for all three.
Each result file records that. At these token counts, cost is unlikely to decide the question. Rate-limit quota
might: one rerank call per semantic search doubles or triples the provider calls a search makes.

## Repeatability

* **Within a run**, the same candidates were reranked twice:
  * Rerank 1B returned an identical order in 20 of 20 pairs.
  * Rerank 8B returned an identical order in 18 of 18 pairs; 2 pairs timed out.

  The order is deterministic for a fixed input.
* **Across runs** (run 1 vs run 3, 124 queries):
  * A and B produced identical lists for every query.
  * C produced identical lists for 121 of 124 queries. In d31 the target moved from rank 1 to rank 2 with no
    error. In c-balance the order of non-target words changed. In c-tenacious run 3 timed out and served A's
    order, with the target still first.
  * C's MRR was 0.488 in run 1 and 0.484 in run 3.
* **Latency is not repeatable.** Rerank 8B's HTTP p50 went from 102 ms to 527 ms between runs 20 minutes apart, and
  query embedding went from 94 ms to 258 ms. This is the shared hosted endpoint, not the request.

## Interpretation

* **Rerank 1B** adds no relevance on production candidates. It does not add relevance on 20-candidate lists
  either: B20 − A20 is +0.019 on descriptions, CI crossing zero, 10 better and 8 worse. B20 − A looks positive
  (+0.091), but that gain comes from removing the floor, not from the reranker. Rerank 1B is fast and reliable, but
  it does not earn a place in search.
* **Rerank 8B** improves ranking within the list it is given. It is limited by how many correct words the floored
  list contains: 54 of 64 descriptions and 9 of 60 cloze queries. That is why C gains +0.08 while C20 gains +0.16
  over the same unfloored list. The gain holds across sets, modes and runs, and it is not a single-metric artefact:
  MRR, NDCG@10 and R@1 move together.

  The cost is the endpoint's latency tail and occasional calls that hang. On a search box that answers in about
  260 ms today, the p50 grows to about 700 ms, and 1 search in 5 waits the full timeout budget and then gets today's
  result.
* **The similarity floor** is the largest single loss in today's search on these query styles: it removes 32 of 124
  correct answers. `ai/dedup.py` records the description floor's calibration as Recall@5 1.000 → 0.997. On
  paraphrases that avoid the definition's wording, the floored candidate recall is 0.844. A lower floor shows more
  unrelated words, and this experiment does not measure that cost, so the floor should not be changed on this
  evidence alone.

## Proposed integration design (not implemented)

This design is only for the case where a later phase still wants Rerank 8B. Nothing here is built except the
flag-gated function `ai.tasks.rerank.rerank_candidates`, which nothing calls.

1. **Gate.** Three conditions must all hold:
   * env `AI_SEARCH_RERANK_EXPERIMENT` is on (default off);
   * the model is enabled by an admin (both rerankers are registered `enabled=False`);
   * the query is in `description` or `sentence` mode. One-word queries are served by the exact stage and the
     headword floor.
2. **Where.** Inside `hybrid_search`, between the semantic stage and `_merge_results`. Rerank only the semantic
   candidates. Exact, prefix and text matches keep their place above them, as today.
3. **Candidates.**
   * Call `match_word_embeddings` with `match_count = 20` and a candidate floor below the display floor.
   * Rerank, then decide what to display with a reranker-logit threshold calibrated separately. The logits are in
     `RerankOutcome.logits`.
   * On any fallback, apply the production floor to the embedding order. That reproduces today's result exactly.
4. **Timeout and fallback.**
   * `asyncio.wait_for` with 1.5 s.
   * Fall back on timeout, any `AIError` (rate limit, degraded model, budget), malformed rankings, or any other
     exception. Already tested in `backend/tests/test_rerank_experiment.py`.
   * The gateway's breaker and the `rerank` token budget (`AI_TOKEN_BUDGET_RERANK`) apply unchanged.
5. **Shadow mode first.** Serve A, and run the rerank in the background for a sample of searches. Log only latency,
   outcome code, candidate count and whether the top result would change; no query text. This measures the
   production latency distribution without any user waiting for it.
6. **Observability.** The gateway already records `rerank` usage per call (model, latency, status, tokens). Add a
   fallback-rate panel to admin diagnostics. Proposed alert: fallback rate above 20% over 15 minutes.
7. **Caching (optional).** Cache the order per normalised query and candidate-id set for 10 minutes. Repeated
   searches would then skip the call. Not measured here.
8. **No migration and no embedding change.** Reranking only reorders what Embed 1B retrieved.

A dedicated or paid NVIDIA deployment with a latency commitment would change the latency side of this assessment.
None was available for this experiment.

## Limitations

* Corpus of 271 words. Production has about 767 published words, the size `ai/dedup.py` was calibrated on. More
  words means more near neighbours, which probably helps a reranker more than it helps embeddings, but this was
  not measured.
* Binary, single-target judgements. Near-synonyms in the corpus (reduce/decrease, scrutinize/scrutiny,
  improve/enhance) count as misses. A ranking that is arguably fine is scored as wrong, the same way for every
  configuration.
* The description queries were written by one author. They are leak-checked, but they are not real learner logs.
  The sandbox has no production search logs, and using customer data was out of scope.
* The cloze set is noisy (short, ambiguous sentences). It is used only as a secondary signal.
* Two complete runs on one day. The provider latency changed a lot between them, so the latency figures are a
  sample, not a service level.
* Unrelated words shown to the user (the floor's purpose) are not measured. A20, B20 and C20 always return 20
  results.
* The CI runner's network path to NVIDIA is not Render's.

## Reproducibility

* **Live run.** Push a change to `backend/benchmarks/retrieval/RUN` on `experiment/retrieval-rerank`, or dispatch
  `.github/workflows/retrieval-quality.yml` (inputs `max_calls`, `rpm`).
  1. The mocked job runs first (`tests/test_retrieval_quality_experiment.py`, `tests/test_rerank_experiment.py`).
  2. The live job starts PostgreSQL 16 + pgvector, applies migrations 001–024 and runs:

     ```
     python tools/retrieval_quality_experiment.py --out results.json
     ```

     The defaults are 64 descriptions, 60 cloze queries, a 20-query repeat pass, the no-floor arm, a 15 s rerank
     timeout, 760 maximum calls and 36 per minute.
  3. The workflow uploads `results.json` and `summary.txt` as the `retrieval-quality` artifact.
* **Offline analysis** (no key, no database):

  ```
  python tools/retrieval_quality_experiment.py analyze results.json --compare earlier.json
  ```

  It prints the timeout-budget table, the floor effect, MRR by mode and the run-to-run comparison.
* Everything except the provider's answers is deterministic: corpus order, query samples, bootstrap seeds and the
  reranker call order.
* Raw files:
  * `backend/benchmarks/retrieval/results/run1-49137360794.json` (+ `-summary.txt`);
  * `run3-49140698109.json` (+ `-summary.txt`, `-analysis.json`, `-analysis.txt`).

## Files

| File | Purpose |
|---|---|
| `backend/ai/tasks/rerank.py` | Flag-gated rerank prototype (`rerank_candidates`, `apply_rankings`). Not called by the application |
| `backend/tools/retrieval_quality_experiment.py` | The experiment runner and offline analysis |
| `backend/benchmarks/retrieval/description_queries.json` | 64 leak-checked description queries |
| `backend/benchmarks/retrieval/RUN` | Run marker for the live workflow |
| `backend/benchmarks/retrieval/results/` | Raw results of runs 1 and 3 |
| `backend/tests/test_rerank_experiment.py` | Ordering, empty input, malformed responses, timeouts, provider errors, fallback, default-off flag, production path never reranks |
| `backend/tests/test_retrieval_quality_experiment.py` | Corpus and query construction, leak checks, metrics, statistics, isolation refusals, mocked end-to-end runs, call cap, timeouts, partial results, budget analysis |
| `.github/workflows/retrieval-quality.yml` | Mocked then bounded live job |
| `.github/workflows/backend-auth-tests.yml` | Adds both test files to the backend test job and both modules to the compile check |
