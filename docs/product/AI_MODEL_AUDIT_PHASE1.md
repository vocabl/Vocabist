# Vocabist AI model audit and benchmark: Phase 1

Branch `audit/ai-model-benchmark-phase1` (from `fix/vocabulary-generation-target`, so it
measures the current gateway with per-call token accounting). Nothing here changes production
routing, the registry, stored embeddings, the review queue or any database.

## Status: live benchmark COMPLETED (run 48598650133)

| Item | Value |
|---|---|
| Workflow run | https://github.com/vocabl/Vocabist/actions/runs/48598650133 (`workflow_dispatch`, success) |
| Commit benchmarked | `edb93d997d9b57110f0236927af88610ecd6274c` on `audit/ai-model-benchmark-phase1` |
| Window | 2026-12-10 16:55:37Z to 18:29:42Z (94 min) |
| Outbound calls | **528** of the 1,400 cap (3 of them gRPC TTS), paced at 20 requests per minute |
| HTTP outcomes | 483 × 200, 19 × 404, 5 × 410, 3 × 422, 1 × 503, 14 × no response (timeouts), 3 × TTS OK |
| Discovery | `GET /v1/models` returned HTTP 200 with 33 models |
| Artifacts | `backend/benchmarks/phase1/`: `results.json`, `report.md`, `calls.json`, `samples/`, `latency_corrected.json` |

The earlier run 48581123807 failed only because the secret had not been added yet. In this run
the `mocked` job passed and the `live` job passed its secret check. The key appears as `***` in
the job log, and a search of every artifact for `nvapi-` found nothing. The key is read from the
environment and only placed in an `Authorization` header.

Nothing here changes production routing, the registry, stored embeddings, the review queue or any
database. All figures below come from that run, except where a line says "recomputed".

### Measurement defect found and fixed in the harness

The harness timers wrapped the rate limiter's sleep. At 20 requests per minute that adds about
3 s to every short call, so the report printed about 3,000 ms for translation, embeddings and
similar tasks that really take 270 to 550 ms. The per-call `ms` in `calls.json` is measured after
the limiter and is correct. The fix (`stopwatch()` / `elapsed_ms()` in `tools/ai_model_benchmark.py`)
removes the wait from all workload timers and adds a per-model `call_latency_ms` block to
`results.json` for future runs. Corrected figures for this run are in `latency_corrected.json`.
Vocabulary scores were affected by at most 0.1 point (calls of 8 to 60 s dwarf the wait), so
the finalists and their order do not change. The fix was verified only by compilation here; the
mocked test runs in CI (see "Verification of the fix").

### Vocabulary generation

Stage 1 is 12 samples of 10 words per model. Stage 2 is 30 samples (300 words) for the top 3.
The weights are in section 4–6.

| Model | Stage 1 score | Stage 2 score | New unique words (stage 2) | JSON | Median call | Tokens per new word |
|---|---|---|---|---|---|---|
| Nemotron 3.5 Super VL 120B | 97.8 | 88.6 | 211 / 300 | 0.75 | 10.6 s | 201 |
| Nemotron 3.5 Bolt E4B | 92.9 | 88.3 | 160 / 300 | 0.82 | 9.1 s | 186 |
| Nemotron 3 Ultra 550B | 89.7 | **91.7** | 235 / 300 | 1.00 | 31.5 s | 173 |
| Nemotron 3.5 Lightning 30B (production primary) | 68.0 | not selected | 52 / 120 | 0.24 | 10.9 s | 284 |
| Nemotron 3 Nano Omni 30B | 58.4 | not selected | 16 / 120 | 0.11 | 1.8 s | 728 |
| Inkling 2 Mini | 0.0 | not selected | 0 / 120 | 0.00 | none | none |
| Inkling 2 Small | 0.0 | not selected | 0 / 120 | 0.00 | none | none |
| Step 5 Preview | 0.0 | not selected | 0 / 120 | 0.00 | none | none |

* **Finalists chosen automatically** (top 3 by stage 1): Super VL, Bolt, Ultra.
* **Production primary:** Lightning returned unusable JSON on 6 of 12 calls (`malformed_output`, 550 to
  1,046 completion tokens, so not a token-cap cut-off).
* **Inkling 2 Mini and Step 5 Preview:** every call used its whole 1,900-token completion budget and
  came back malformed. The probe responses show the models spend the budget on reasoning tokens (15 of
  16 and 16 of 16, empty reply). Inkling 2 Small timed out after about 180 s on 12 of 12 calls. These
  results mean "failed under Vocabist's production request shape", **not** "cannot generate
  vocabulary": the harness only disables thinking for `nvidia/nemotron-3*` ids. Treat them as not
  conclusively tested for this workload.
* **Other findings:** self-duplicates are the main cost (Bolt repeats 55 of 300, Ultra 38, Super VL 34).
  Ultra is 3 to 5 times slower than the others (p95 58.6 s).

Controlled 100-word runs on the production engine (A1 / IELTS / noun, in-memory, 271-word bank):

| Model | Status | Stop reason | New | Candidates | Duplicates | Failed batches | Tokens | Time |
|---|---|---|---|---|---|---|---|---|
| Super VL | COMPLETED | target_reached | **100** | 184 | 80 | 3 | 28,370 | 256 s |
| Bolt | PARTIAL | saturated | 64 | 196 | 132 | 0 | 16,775 | 146 s |
| Lightning | PARTIAL | provider_unavailable | 45 | 89 | 27 | 10 | 31,633 | 386 s |

Ultra was not run in the engine test (the harness runs the top 2 plus the current primary).
Replaying the old `main` loop on Lightning failed on its first call (`no_model_available`), so it
shows only that the old loop stops on the first failed batch, not a duplicate rate. The mocked
reproduction in section 7 remains the evidence for the duplicate figures.

### Other text workloads (score 0 to 100; 3 coach words, 1 quiz call and 1 reasoning call per model)

| Model | AI coach | Quiz | Reasoning (8 items) | Vision recall |
|---|---|---|---|---|
| Lightning | 100 | 50 | 75 | n/a |
| Bolt | 100 | 50 | 100 | n/a |
| Super VL | 100 | 100 | 100 | 1.00 |
| Inkling 2 Mini | 100 | 100 | 100 | 1.00 |
| Inkling 2 Small | 100 | 100 | 100 | 1.00 (68 s) |
| Step 5 Preview | 33.3 | 0 | 100 | 0.00 (88 s) |
| Nano Omni | 100 | 94.4 | 75 | 1.00 |
| Ultra | 100 | 50 | 100 | n/a |

The sample is tiny (one quiz call per model), so a 50 against a 100 is one bad question set, not a
ranking. Flashcards scored 100 for every model, but it is a prospective workload with no product feature.

### Translation (6 sentences × fr / es / de = 18 per model; chrF against one reference)

| Model | chrF | Target language correct | Median latency (recomputed) |
|---|---|---|---|
| Super VL | 95.1 | 100% | 546 ms |
| Bolt | 92.5 | 100% | 400 ms |
| Riva Translate 4B (current primary) | 91.5 | 100% | 374 ms |

The three are within 4 chrF of each other on one reference per sentence, which is not enough to
displace Riva.

### Embeddings and reranking (271 definitions, 60 queries)

| Model | Dimensions | recall@1 | recall@5 | MRR | Median call (recomputed) |
|---|---|---|---|---|---|
| Embed 1B (current) | 2048 | 0.667 | 0.983 | 0.807 | 274 ms |
| Embed 8B | **4096** | 0.767 | 0.983 | 0.860 | 333 ms (p95 1,118) |
| Embed 1B + Rerank 1B | | 0.700 | 0.967 | 0.812 | 225 ms |
| Embed 1B + Rerank 8B | | **0.900** | **1.000** | **0.944** | 3,941 ms |

* **Embed 8B returns 4096 dimensions.** The earlier assumption in this document (2048-d like the 1B) was
  wrong. It does not fit `vector(2048)` and is above pgvector's 2,000-dimension index limit; using it
  would need requested dimensions (not tested) or a schema change plus a full re-embed.
* **Rerankers:** both work on `https://ai.api.nvidia.com/v1/retrieval/nvidia/<model>/reranking`. The
  underscore URL form returned 404 once for each, which explains the forum report. Rerank 8B gives the
  largest accuracy gain but costs about 4 s per query.

### Specialist endpoints

| Endpoint | Result |
|---|---|
| Magpie TTS (gRPC) | 3 of 3 valid WAVs, 22,050 Hz, 1.7 to 2.5 s of audio, generated in 258 to 665 ms |
| Nemotron 3.5 Content Safety | accuracy 1.0 on 6 labelled inputs (small sample) |
| Nemotron Nano Omni as ASR | WER 4.8% over 3 phrases through chat `input_audio`; `/audio/transcriptions` is 404 |
| Nemotron Transcribe | **not available**: HTTP 404 on `/audio/transcriptions` and chat `input_audio` (6 calls). It is not in `/v1/models`. |
| Nemotron 3.5 Parse | **not tested**: HTTP 404 on both chat forms tried. The correct hosted endpoint is unknown. |
| GLiNER2 PII | **not tested**: chat form returned HTTP 422 (request shape rejected), two other forms 404. |

### Availability

| Model | Result |
|---|---|
| Lightning, Bolt, Super VL, Embed 1B, Riva, Inkling 2 Mini, Step 5, Nano Omni, Ultra | AVAILABLE (HTTP 200) |
| Inkling 2 Small | AVAILABLE but very slow (probe 14.5 s; 12 of 20 calls timed out) |
| Embed 8B, Rerank 1B, Rerank 8B, Content Safety | AVAILABLE |
| MiniMax M3.1 Flash, GLM-5.3-Flash | **NO_RESPONSE**: one probe each, 120 s timeout (not retried) |
| Kimi K3.1 Pro | **HTTP 503** on one probe (router queue wait limit); no authorization error seen |
| Kimi K3, GPT-OSS-20B, Nemotron 3 Embed 1B, Nemotron 3 Super, Muse Glimmer | **HTTP 410 confirmed live** for all five; none is in `/v1/models` |

MiniMax, GLM and Kimi K3.1 Pro each got a single probe, so "unavailable" means "did not answer in that
one attempt", not a measured failure rate.

### Verification of the fix

Commit `c068363` carries the harness fix. Run 48617818496 (https://github.com/vocabl/Vocabist/actions/runs/48617818496),
dispatched with `max_calls=1` so it could make at most one call, passed the `mocked` job, which runs the
full orchestration against a fake NVIDIA through the real gateway (`tests/test_ai_model_benchmark.py`).
Gitleaks and the pre-commit checker also passed on that commit. The sandbox has no PyPI access, so
pytest was not run locally. The capped run's `live` job is not a benchmark result and must not be used
as one. The latency fix has not yet been exercised by a full live run, so `latency_corrected.json`
(recomputed from `calls.json`) is the source of corrected latencies for run 48598650133.

## Phase 1 closure: targeted tests and final model selection

Two small live runs resolved the uncertainties the full run left, without repeating it. Both used the
repository secret, the same 20 requests/minute limiter and the same exact-model pinning; neither touched
production routing, the registry, a database or a migration.

| Run | Purpose | Calls | Link |
|---|---|---|---|
| 48623499103 | reasoning controls for Inkling and Step, three timed attempts at each third-party model, GLiNER2 request shapes | 56 | https://github.com/vocabl/Vocabist/actions/runs/48623499103 |
| 48628250880 | default-effort baseline, 12-sample Inkling 2 Mini stage, one more GLiNER2 shape | 20 | https://github.com/vocabl/Vocabist/actions/runs/48628250880 |

Together 76 calls (full run: 528). Artifacts: `backend/benchmarks/phase1/results_targeted*.json`,
`calls_targeted*.json`. The key was masked in both job logs and absent from both artifacts.

### 1. Reasoning controls: why Inkling and Step scored 0.0

The Phase 1 failure was a **request-configuration problem for Inkling 2 Mini, not a capability problem**.
Documented controls tested (vendor documentation; NVIDIA's own reference pages refuse automated fetching,
so each field was accepted or rejected by the hosted endpoint itself): `reasoning_effort`, a larger
`max_tokens`, `response_format`. Samples are the same A1 IELTS noun / B1 GRE adjective / C1 GMAT mixed /
A2 TOEFL verb plan as the full run; scoring is the same, but without the LLM judge (deterministic checks only),
so these scores are comparable with the deterministic half of the full run's scores, not with its blended scores.

| Model | Configuration | Valid calls | Score | New unique | Median call | What happened |
|---|---|---|---|---|---|---|
| Inkling 2 Mini | `reasoning_effort: none`, 1,900 tokens (production budget) | 0 / 4 | 0.0 | 0 / 40 | none | "none" still reasons (246 reasoning tokens in a diagnostic); a full entry set needs more than 1,900 output tokens |
| Inkling 2 Mini | `reasoning_effort: low`, 1,900 | 1 / 4 | 50.9 | 10 / 40 | 7.3 s | budget too small |
| Inkling 2 Mini | **`reasoning_effort: low`, 6,000** | **4 / 4** | 94.7 | 34 / 40 | 14.3 s | works |
| Inkling 2 Mini | default effort, 6,000 | 0 / 2 | 0.0 | 0 / 20 | none | **both calls used all 6,000 tokens on reasoning and were cut off**: a bigger budget alone does not fix it |
| Inkling 2 Mini | **`reasoning_effort: low`, 6,000, 12 samples** | **12 / 12** | **93.4** | **104 / 120** | 13.3 s (p95 26.6 s) | 2,206 to 4,640 output tokens per call; 391 tokens per new word |
| Step 5 Preview | `reasoning_effort: low`, 1,900 | 0 / 4 | 0.0 | 0 / 40 | none | truncated |
| Step 5 Preview | `reasoning_effort: low`, 6,000 | 1 / 4 | 62.6 | 7 / 40 | 79.5 s | one timeout at 150 s; slow |
| Step 5 Preview | default effort, 6,000 | 0 / 2 | 0.0 | 0 / 20 | none | both timed out at 150 s |
| Inkling 2 Small | `reasoning_effort: low`, 1,900 | 1 / 2 | 70.5 | 10 / 20 | 82 s | one timeout at 150 s |

* A diagnostic call per configuration shows where the output tokens go. At the production budget Inkling Mini
  used 215 to 246 reasoning tokens at effort none/low and 382 at default effort on a small request, and
  `finish_reason` was `stop`; the real 10-word vocabulary request needs far more output than the diagnostic,
  which is why the real calls failed at 1,900 tokens.
* `response_format: {"type": "json_object"}` was accepted by Inkling 2 Mini, Inkling 2 Small, Step 5 Preview and
  MiniMax M3.1 Flash (each returned 10 parsed entries); the GLM-5.3-Flash JSON-mode call timed out at 150 s.
* **Harness confound fixed:** the Phase 1 harness gave every candidate the `reasoning` capability, which made the
  provider prepend a Nemotron-only "detailed thinking off" system message to JSON requests for Inkling, Step and
  GLM. That instruction is now an explicit per-model flag; the closure probes registered their models without it.
* **Classification:** Inkling 2 Mini = **RECOMMENDED FALLBACK** for bulk vocabulary generation, *conditional* on
  `reasoning_effort=low` and an output floor of 6,000 tokens. Step 5 Preview and Inkling 2 Small = **NOT
  RECOMMENDED**: 54 to 82 s median network time and 150 s timeouts, with no control that switches thinking off
  (Step documents low / medium / high only).

### 2. Third-party models: three attempts each, failure modes kept apart

Each model got two back-to-back short probes (19:04 to 19:07 UTC) and one more about 18 minutes later,
using the documented low reasoning effort and a 90 s timeout, then a vocabulary configuration with a 6,000-token
budget and a 150 s timeout. A single failure ranks nothing; the verdict below is the pattern.

| Model | 3 short probes | Vocabulary configuration | Failure mode | Verdict |
|---|---|---|---|---|
| MiniMax M3.1 Flash | timeout, timeout, timeout (90 s each) | 1 of 2 valid (score 64.0); one 142 s call, one 150 s timeout; JSON mode answered in 117 s | **latency** (it answers, after 117 to 142 s; thinking cannot be disabled, "none" is rejected) | NOT RECOMMENDED |
| GLM-5.3-Flash | timeout, timeout, timeout (90 s each) | 2 of 2 valid (score 85.9, 18 / 20 new unique), calls about 80 s; JSON-mode call timed out at 150 s | **latency** (quality is good; forced thinking) | NOT RECOMMENDED for interactive or bulk use |
| Kimi K3.1 Pro | HTTP 503 (15.1 s), OK (10.4 s), HTTP 503 (15.2 s) | 0 of 2 (both HTTP 503); a diagnostic call succeeded in 45.6 s | **provider capacity**: `503 Overloaded`, "router policy class default queue max_wait_ms limit reached". No authorization failure and no rate-limit (429) was ever seen | NOT RECOMMENDED (intermittent) |

The earlier forum report that Kimi K3.1 Pro rejects API calls with an authorization error did not reproduce:
the key was accepted on every call that reached the model.

### 3. Specialist endpoints: documented formats only

| Endpoint | Documentation found | Calls spent | Result and classification |
|---|---|---|---|
| Nemotron 3.5 Parse | the hosted API reference describes one PNG/JPEG per request as a multipart upload; the self-hosted NIM documents a `tools` field on chat completions. The hosted reference page refuses automated fetching, so the hosted URL could not be read | 0 (2 in the full run, both 404) | **UNVERIFIED.** Guessing URLs would only repeat 404s; the catalogue page is not evidence of a hosted API |
| GLiNER2 PII | Fastino documents `/v1/chat/completions` with a `schema` dictionary (entities, classifications, ...) and says a flat label array is deprecated | 4 shapes, 1 call each: messages only, `schema.entities` list, `schema.entities` dict, top-level `labels` | **UNVERIFIED.** Every shape returned HTTP 422 `invalid extraction request; check model, messages, labels and parameters`; the hosted wrapper's request format could not be established |
| Nemotron Transcribe | NVIDIA's Speech NIM documents HTTP `/v1/audio/transcriptions` for the self-hosted container; the catalogue labels the model "Downloadable" (no hosted endpoint), unlike Parse which is labelled Free Endpoint | 0 (6 in the full run, all 404) | **NOT HOSTED.** Nemotron Nano Omni transcribed 3 test phrases at 4.8% WER through chat `input_audio`, which is a different, experimental route |

### 4. Latency fix verification

* **Implementation:** `stopwatch()` / `elapsed_ms()` in `tools/ai_model_benchmark.py`. The rate limiter adds the time
  it spent queueing to the caller's wait account, and every workload timer subtracts it, so a measurement is
  the request's own time.
* **Tests (`tests/test_ai_benchmark_latency.py`, mocked, run in all three workflow runs above):**
  1. three sequential acquires wait 0.4 s in total and the "request" takes 0.3 s: the stopwatch reports about
     300 ms (not about 700 ms), while a wall-clock timer would report about 700 ms;
  2. with no limiter wait the whole 250 ms call is counted;
  3. two concurrent requests sharing one limiter each report only their own time (about 100 ms) even though one of
     them queued 0.3 s;
  4. an exhausted call budget does not corrupt the wait account;
  5. the patched provider hook logs about 50 ms for a 50 ms request that queued 0.4 s;
  6. the committed `latency_corrected.json` equals what `tools/ai_latency_recompute.py` derives from the committed
     `calls.json` (and the closure call logs), field for field;
  7. the pacing-inflated published figure (Riva 3,006 ms) differs from the recomputed one (374 ms).
* **Provenance:** the committed `calls.json` is byte-identical to the CI artifact of run 48598650133 (SHA-256
  `0421d8b4b596848fdbcc1e00f756be662ede8604ce8a5970560a1098abd37f72`, checked by downloading the artifact again), and
  `latency_corrected.json` records that hash. Vocabulary scores changed by at most 0.1 point.

### 5. Final model-selection matrix

Rule used: no model is chosen on one metric. Each row weighs quality, new-unique-word yield, latency, valid-output
rate, endpoint availability and operating constraints (rate limits are per key and unpublished; no price exists
for these free endpoints). Scores are Phase 1 measurements on Vocabist's prompts.

| Model | Quality (vocabulary) | Yield | Latency (median call) | Valid output | Availability | Verdict |
|---|---|---|---|---|---|---|
| Nemotron 3.5 **Super VL** 120B | stage 1 97.8, stage 2 88.6 | 211 / 300; engine run **100 / 100** | 8.3 s | 12 / 12 (stage 1), **26 / 30** (stage 2; JSON 0.75) | all calls answered; 4 of 30 calls needed a fallback | **PRIMARY** for bulk generation, with Bolt behind it |
| Nemotron 3.5 **Bolt** E4B | stage 1 92.9, stage 2 88.3 | 160 / 300; engine run 64 / 100 (saturates) | 7.2 s | 12 / 12, 30 / 30 | all calls answered | **FALLBACK 1**; also the primary for fast tasks |
| Nemotron 3 **Ultra** 550B | stage 1 89.7, stage 2 **91.7** | 235 / 300 | **26 to 31 s**, p95 56 s | 12 / 12, 30 / 30 | all calls answered | **OPTIONAL offline tier**: best quality, too slow for interactive use; registered inactive |
| Inkling 2 **Mini** (effort low, 6,000 tokens) | 93.4 (12 samples, no judge) | 104 / 120 | 10 to 13 s, p95 29 s | 12 / 12 | all calls answered | **FALLBACK 2** (third-party finalist); 391 tokens per new word, 2x the Nemotron models |
| Nemotron 3.5 **Lightning** 30B (current primary) | 68.0 | 52 / 120; engine run 45 / 100 | 13 s, p95 52 s | 6 / 12 (half returned unusable JSON) | answered, but unreliable | **LAST fallback** only |
| Nemotron 3 Nano Omni | 58.4 | 16 / 120 | 2.2 s | 7 / 12 (JSON 0.11) | answered | not for generation |
| Step 5 Preview | 62.6 (1 of 4 valid) | 7 / 40 | 54 s | 1 / 4 | answered, with 150 s timeouts | not recommended |
| Inkling 2 Small | 70.5 (1 of 2 valid) | 10 / 20 | 82 s | 1 / 2 | answered, with a timeout | not recommended |
| GLM-5.3-Flash | 85.9 (2 of 2 valid) | 18 / 20 | about 80 to 100 s | 2 / 2 | answered; one 150 s timeout | not recommended (latency) |
| MiniMax M3.1 Flash | 64.0 (1 of 2 valid) | 7 / 20 | 117 to 142 s | 1 / 2 | answered very slowly | not recommended (latency) |
| Kimi K3.1 Pro | none (0 of 2 valid) | 0 / 20 | n/a | 0 / 2 | HTTP 503 Overloaded | not recommended (capacity) |

| Workload | Selection | Evidence |
|---|---|---|
| Bulk vocabulary generation | Super VL, then Bolt, then Inkling 2 Mini (effort low, 6,000 tokens), then Lightning | table above |
| Fast generation, enrichment, classification | Bolt, then Super VL, then Lightning | Bolt 12 / 12 valid and 7.2 s median |
| Advanced reasoning, AI coach | Super VL (unchanged), Lightning, Bolt | coach 100 for all but Step; reasoning 100 for Super VL, Bolt, Ultra, Inkling; 75 for Lightning and Nano Omni (8 items, one call each: weak evidence) |
| Translation | **Riva** (baseline kept), then Super VL, then Bolt | chrF 91.5 / 95.1 / 92.5 on 18 sentences against one reference, all 100% in the right language; the 4-point spread is not enough to replace the baseline |
| Embeddings | **Embed 1B (2048-d)** kept | Embed 8B retrieves better (MRR 0.860 vs 0.807) but returns 4096 dimensions: **not adopted** until a migration with rollback exists |
| Reranking | none (capability exists, nothing routes to it) | Rerank 8B: recall@1 0.900 but 3.9 s per query; Rerank 1B: 0.700, no meaningful gain |
| TTS | **Magpie** kept | 3 / 3 valid audio |
| Vision | Super VL kept | Inkling Mini and Nano Omni each scored recall 1.0 on one image: not enough to add a fallback |
| Document parsing, speech recognition, PII | none | Parse and GLiNER2 hosted formats unverified; Transcribe not hosted |
| Content safety | none wired | Content Safety 6 / 6 correct: too small a sample to add to a workflow |

### Unresolved after closure

1. Inkling 2 Mini has 12 samples and no stage-2 or 100-word engine run; its quality is not judged by an LLM.
2. Nemotron Parse and GLiNER2 PII: the hosted request formats are unknown (documentation pages unreachable to automated fetch).
3. Rerank, content safety, Nano Omni audio: tested on very small sets; nothing in Vocabist needs them.
4. Quota: NVIDIA publishes no per-model limit; none of the 604 calls across the three runs returned HTTP 429.
5. Quiz and reasoning scores come from one call per model.

## 1. Repository audit

| Area | Finding (repository) |
|---|---|
| Branches | `main` (936b6dd); `fix/vocabulary-generation-target` (89aac09, unmerged generation fix: f3bb76d, be263ab, 9c0426a, a8ce067, 89aac09); `security/remediation-2026-12` with draft PR #2 (7 commits ahead of its base, untouched); PR #3 branch consolidation report. The local tree has three unrelated files that are left uncommitted (security incident notes, migration plans). |
| Gateway | `backend/ai/gateway.py`: one entry point (`run_chat`/`run_json`, `run_embedding`, `run_speech`, `run_translation`). It retries the same model once on 429/5xx/connection errors, then falls back through the route; per-call token usage, estimates and `Retry-After` exist on the fix branch. |
| Registry | `backend/ai/registry.py`: 11 NVIDIA models, 6 live and 5 retired (below). Retired models are never routable and cannot be re-enabled. |
| Routing | `backend/ai/router.py`: 14 tasks. Admin overrides go through `PUT /api/admin/ai/routing`. **Six routed tasks have no caller** (practice_generation, classification, advanced_vocabulary_analysis, long_document_analysis, advanced_agentic_task, ai_coach_advanced). |
| NVIDIA integration | `backend/ai/providers/nvidia.py`: HTTP `POST /chat/completions` and `/embeddings` on `integrate.api.nvidia.com/v1`; Magpie TTS over NVCF gRPC by function id. **No rerank, document-parse or ASR support.** |
| Vocabulary generation | `ai/tasks/vocabulary.py` → `vocab_generation.py` engine (fix branch). On `main` this is still the old `ai/jobs.py::_run_job` loop (root cause in section 7). |
| Embeddings | `word_embeddings.embedding vector(2048)`, cosine (`<=>`), v1 and v2 rows separated by `(embedding_model, embedding_version)`; v2 = `nvidia/nemotron-3.5-embed-1b`. **No vector index** (exact scan). No `dimensions` parameter is sent. |
| Translation | Riva Translate 4B (5 s timeout), then Super VL, then Bolt; output-language verification; in-process cache. |
| TTS | Magpie TTS Multilingual (NVCF function `877104f7-…`), voices `Magpie-Multilingual.EN-US.*`, then dictionary audio, then device speech. |
| Speech assessment | Azure AI Speech (`ai/speech_assessment.py`), **not** NVIDIA and not through the gateway. |
| Admin Providers & Models | Mobile: `providers.tsx` shows provider *readiness* (not `/ai/providers`); `models.tsx` toggle + ping; `routing.tsx` read-only; `usage.tsx`, `insights.tsx`. Web admin: settings (models, read-only routing), health, analytics. No benchmark UI, no endpoint-health history, no primary/fallback editing UI. |
| Workloads that exist | AI Coach (per-word explanation; the nearest thing to a tutor), vocabulary generation and enrichment, visual capture (image → vocabulary, Super VL), translation, TTS, semantic search, content pre-review, sentence feedback. |
| Workloads that do not exist | AI Tutor (conversational), AI Notes Generator, AI Quiz Generator (practice questions come from `practice_engine.py`, not an LLM), Exam Architect, PYQ intelligence, AI flashcards, reranking, NVIDIA speech recognition, AI document parsing (`/extract-pdf` is local text extraction). |
| Tests | Gateway/NVIDIA (`test_gateway_nvidia.py`, `test_ai_reliability.py`, `test_ai_platform.py`), admin AI API (`test_admin_ai_platform_integration.py`), embeddings (`test_embedding_v2_integration.py`, `test_embedding_calibration_v2.py`), generation (`test_vocab_generation.py`, `test_generation_durability.py`, `test_pg_generation_jobs.py` on the fix branch). |
| Migrations | 001–024 in the reviewed sequence; `proposed/025`–`028` not applied (027 durable jobs and 028 word-key repairs come from the fix branch). |

## 2–3. Provider inventory and exact identifiers

Provider: NVIDIA API Catalog only (`integrate.api.nvidia.com/v1`; retrieval services on
`ai.api.nvidia.com/v1`; NVCF gRPC for TTS). No other provider is configured, and none is
proposed.

"Catalogue" = the model has a page on build.nvidia.com (found by search; the pages refuse
automated fetching, HTTP 403). "Exact id" = the identifier in NVIDIA's own code sample where
one was visible; otherwise the catalogue slug, which the harness checks against the live
`/v1/models` list and never substitutes.

| Grp | Model | Identifier | Source of the id | Publisher | Kind | Catalogue notes | Live result (run 48598650133) |
|---|---|---|---|---|---|---|---|
| A | Nemotron 3.5 Lightning 30B A3B | `nvidia/nemotron-3.5-lightning-30b-a3b` | registry (verified live 2026-12-02 per MODEL_INVENTORY.md) | NVIDIA | chat | production primary for generation | AVAILABLE; vocabulary 68.0, 6/12 calls malformed |
| A | Nemotron 3.5 Bolt E4B | `nvidia/nemotron-3.5-bolt-e4b` | registry | NVIDIA | chat | light tasks, fallback | AVAILABLE; vocabulary 88.3 (stage 2) |
| A | Nemotron 3.5 Super VL 120B A12B | `nvidia/nemotron-3.5-super-vl-120b-a12b` | registry | NVIDIA | chat + vision | coach, review, visual capture | AVAILABLE; vocabulary 88.6 (stage 2), engine 100/100 |
| A | Nemotron 3.5 Embed 1B | `nvidia/nemotron-3.5-embed-1b` | registry | NVIDIA | embedding | 2048-d, dynamic dimensions supported ([support matrix](https://docs.nvidia.com/nim/nemo-retriever/embedding/latest/support-matrix.html)) | AVAILABLE; 2048-d, MRR 0.807 |
| A | Riva Translate 4B Instruct v2 | `nvidia/riva-translate-4b-instruct-v2` | registry | NVIDIA | translation | | AVAILABLE; chrF 91.5 |
| A | Magpie TTS Multilingual | NVCF function `877104f7-e885-42b9-8de8-f6e4c6303969` | registry | NVIDIA | TTS (gRPC) | not a chat model id | WORKS; 3/3 valid WAV |
| B | Inkling 2 Mini | `thinkingmachines/inkling-2-mini` | catalogue slug ([page](https://build.nvidia.com/thinkingmachines/inkling-2-mini)) | Thinking Machines | chat + vision | 26B total / 5B active MoE, up to 1M context ([NeMo docs](https://docs.nvidia.com/nemo/automodel/model-coverage/vision-language-models/thinkingmachines/Inkling-2-Mini)) | AVAILABLE; vocabulary failed (reasoning budget) |
| B | Inkling 2 Small | `thinkingmachines/inkling-2-small` | catalogue slug ([page](https://build.nvidia.com/thinkingmachines/inkling-2-small)) | Thinking Machines | chat + vision | separately listed; 594B total / 17B active, adjustable reasoning effort ([model card](https://build.nvidia.com/thinkingmachines/inkling-2-small/modelcard)) | AVAILABLE but timeouts (12/12 vocabulary calls) |
| B | Nemotron 3.5 Parse | `nvidia/nemotron-3.5-parse` | catalogue slug ([page](https://build.nvidia.com/nvidia/nemotron-3.5-parse)) | NVIDIA | document parser | page image → text, tables, layout, bounding boxes; the API reference mentions one PNG/JPEG per request ([API ref](https://build.nvidia.com/nvidia/nemotron-3.5-parse/apireference)) | NOT TESTED (HTTP 404 on tried forms) |
| B | MiniMax M3.1 Flash | `minimaxai/minimax-m3.1-flash` | catalogue slug ([page](https://build.nvidia.com/minimaxai/minimax-m3.1-flash)) | MiniMax | chat + vision | coding / agentic MoE, 1M context | NO_RESPONSE (120 s, 1 probe) |
| B | Step 5 Preview | `stepfun-ai/step-5-preview` | catalogue slug ([page](https://build.nvidia.com/stepfun-ai/step-5-preview/modelcard)) | StepFun | chat + vision | preview; agentic, finance focus | AVAILABLE; vocabulary failed (reasoning budget), coach 33.3 |
| B | GLM-5.3-Flash | `z-ai/glm-5.3-flash` | NVIDIA code sample ([build page](https://build.nvidia.com/z-ai/glm-5-3-flash/build)) | Z.ai | chat + vision | page lists structured output and reasoning, Free Endpoint available ([page](https://build.nvidia.com/z-ai/glm-5-3-flash)) | NO_RESPONSE (120 s, 1 probe) |
| B | Nemotron 3 Nano Omni 30B A3B Reasoning | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | catalogue slug ([page](https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning)) | NVIDIA | omni (text, image, audio, video) | also a candidate for transcription | AVAILABLE; vocabulary 58.4; ASR WER 4.8% |
| B | Nemotron 3 Ultra 550B A55B | `nvidia/nemotron-3-ultra-550b-a55b` | NVIDIA code sample ([build page](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/build)) | NVIDIA | chat (reasoning) | frontier-scale | AVAILABLE; vocabulary 91.7 (stage 2), 31 s median |
| C | Kimi K3.1 Pro | `moonshotai/kimi-k3.1-pro` | catalogue slug ([page](https://build.nvidia.com/moonshotai/kimi-k3_1-pro/build)); a third-party guide uses the same name | Moonshot AI | chat | **risk:** a forum user reports the Free Endpoint works in the playground but returns an authorization error over the API ([forum](https://forums.developer.nvidia.com/t/requesting-public-api-endpoints-access-for-kimi-k3-1-pro-nvidia-nim/390467)) | HTTP 503 (1 probe) |
| C | Nemotron 3.5 Embed 8B | `nvidia/nemotron-3.5-embed-8b` | catalogue slug | NVIDIA | embedding | expected 2048-d like Embed 1B; **live: 4096-d** ([support matrix](https://docs.nvidia.com/nim/nemo-retriever/embedding/latest/support-matrix.html)); catalogue shows Free Endpoint | AVAILABLE; **4096-d**, MRR 0.860 |
| C | Nemotron 3.5 Rerank 1B | `nvidia/nemotron-3.5-rerank-1b` | catalogue slug ([API ref](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-1b/apireference)) | NVIDIA | reranking | query + passages, 10,240-token pair limit | AVAILABLE; MRR 0.812 |
| C | Nemotron 3.5 Rerank 8B | `nvidia/nemotron-3.5-rerank-8b` | catalogue slug | NVIDIA | reranking | **risk:** forum report of HTTP 404 for both rerankers through a common client ([forum](https://forums.developer.nvidia.com/t/404-not-found-when-using-nvidia-nemotron-3-5-rerank-8b-and-1b-with-nvidiarerank-in-langchain/391205)); the harness tries three documented URL forms | AVAILABLE; MRR 0.944, ~4 s |
| C | Nemotron Transcribe | `nvidia/nemotron-transcribe` (catalogue slug); model `Nemotron-3.5-Transcribe-30B-A4B` | [model card](https://build.nvidia.com/nvidia/nemotron-transcribe/modelcard) | NVIDIA | speech recognition | NIM docs: HTTP `/v1/audio/transcriptions` ([docs](https://docs.nvidia.com/nim/speech/latest/reference/api-references/asr/index.html)); a catalogue listing shows it as "Downloadable", so a hosted free endpoint is **not confirmed** | NOT AVAILABLE (HTTP 404) |
| C | Nemotron 3.5 Content Safety | `nvidia/nemotron-3.5-content-safety` | catalogue slug ([API ref](https://build.nvidia.com/nvidia/nemotron-3.5-content-safety/apireference)) | NVIDIA | moderation | Gemma-3-4B based, multilingual, multimodal | AVAILABLE; accuracy 1.0 (6 inputs) |
| C | GLiNER2 PII | `fastino/gliner2-pii` | catalogue slug ([model card](https://build.nvidia.com/fastino/gliner2-pii/modelcard)) | Fastino | PII detection | 42 entity types, 7 languages, 16,384-character limit | NOT TESTED (HTTP 422 / 404) |
| D | Kimi K3 | `moonshotai/kimi-k3` | registry | Moonshot AI | chat | retired in registry: HTTP 410, end of life 2026-10-15 | RETIRED confirmed (HTTP 410) |
| D | GPT-OSS-20B | `openai/gpt-oss-20b` | registry | OpenAI | chat | retired: HTTP 410, end of life 2026-11-18 | RETIRED confirmed (HTTP 410) |
| D | Nemotron 3 Embed 1B | `nvidia/nemotron-3-embed-1b` | registry | NVIDIA | embedding | retired: HTTP 410, end of life 2026-11-23 (767 v1 vectors kept) | RETIRED confirmed (HTTP 410) |
| D | Nemotron 3 Super 120B A12B | `nvidia/nemotron-3-super-120b-a12b` | registry | NVIDIA | chat | retired: HTTP 410 observed 2026-12-02 | RETIRED confirmed (HTTP 410) |
| D | Muse Glimmer 30B | `meta/muse-glimmer-30b` | registry | Meta | chat + vision | retired: HTTP 410, end of life 2026-11-24 | RETIRED confirmed (HTTP 410) |

Rate limits and quota: on the free tier NVIDIA documents rate limits, not per-token billing. The
limit is up to about 40 requests per minute for most models and is not unlimited. NVIDIA staff
state the limits vary by model and are not published
([catalogue](https://build.nvidia.com/search?label=BioNemo,NIM,DNA%20Generation),
[forum](https://forums.developer.nvidia.com/t/request-more-4-000-credits-option-on-build-nvidia-com/344567)).
A Free Endpoint badge is therefore treated as "may be callable, at an unpublished rate", not
as guaranteed availability. Cost per token: none published for the free endpoints, so no cost
estimate is given.

Deprecation: the five group D models are retired in the repository on the basis of HTTP 410
answers recorded in late 2026. This was re-confirmed live in run 48598650133: all five answered HTTP 410 and none is listed in `/v1/models`.

## 4–6. Benchmark design (results are in the live results section above)

`backend/tools/ai_model_benchmark.py`, run by `.github/workflows/ai-model-benchmark.yml`:

* **Discovery and probes:** `GET /v1/models`, then a minimal, kind-appropriate call per model.
  It records HTTP status, latency, usage and the error body (never the key). An identifier is
  used only if it is listed or answers; similar listed ids are reported, never substituted.
* **Through the real gateway:** chat, translation, embeddings and TTS go through
  `ai.gateway`. Each request is pinned to one model, so a fallback can't produce someone
  else's result. Candidates are registered in the benchmark process only, and state goes to a
  temp directory. Reranking, parsing, ASR and PII use direct HTTP, because the gateway has no
  such capability.
* **Vocabulary generation:** identical prompts for every model. Stage 1 runs 12 samples of 10
  words, covering every CEFR level, exam (IELTS, TOEFL, GRE, SAT, GMAT, CEFR) and part of
  speech at least twice. The top 3 are extended to 30 samples (300 words). The top 2 plus the
  current primary each get a controlled 100-word run on the production engine (in memory,
  A1/IELTS/noun, against the 271-word curated library). The pre-fix loop is replayed live on
  the current primary.
* **Scoring:** weights definition 25, example 20, difficulty 15, JSON 15, uniqueness 15, latency
  and reliability 10.
  * Deterministic checks carry at least half of every quality weight: project validation,
    circular-definition and example-uses-word checks (`answer_leak.mention`), claimed CEFR,
    word frequency (wordfreq Zipf), and part of speech.
  * A judge from a different model supplies the other half.
  * Uniqueness counts only new words not in the bank and not repeated by the same model.
  * Every output is kept in `samples/` for human review.
* **Other workloads:** each uses task-specific metrics.
  * AI Coach (Vocabist's real prompt); quiz (4 distinct options, one correct, no answer leak);
    reasoning (8 items with known answers); flashcards (prospective).
  * Translation: chrF against hand-written fr/es/de references, plus a language check.
  * Vision: vocabulary extraction from a rendered page.
  * Document parsing: character error rate (CER), Parse only, not compared with general LLMs.
  * TTS: valid WAV and duration. ASR: WER on that audio; omni models are flagged as general LLMs.
  * Embeddings: dimensions, recall@1/@5 and MRR on 60 queries. Each query is a curated example
    sentence with the word blanked, against 271 definitions.
  * Reranking: of the embed-1b top 20. Content safety: 6 labelled inputs. PII: span recall.
  * Notes, Exam Architect and PYQ have no feature, specification or ground truth, so they are
    NOT TESTED.
* **Mocked verification:** `tests/test_ai_model_benchmark.py` runs the whole orchestration
  against a fake NVIDIA, through the real gateway, in CI. These are **mocked** results, never
  reported as live.

## 7. Generation stopping: root cause (repository evidence + isolated reproduction)

Lifecycle on `main`:
1. `POST /api/admin/vocabulary/bulk-generate` or `/ai/jobs` (count ≤ 500) calls
   `ai/jobs.create_generation_job`, which writes a JSON file and starts a fire-and-forget task.
2. `_run_job` asks for `need = min(25, remaining + 3)` words per batch, through route
   lightning → super-vl → bolt.
3. Duplicates are checked by `bulk_ingest` (normalized key against the bank, reloaded every
   batch). Status: FAILED if 0 new words, PARTIAL if fewer than requested, otherwise COMPLETED.
4. The admin screen showed generated, new, duplicate and rejected counts against the requested
   number.

Stopping conditions, in order:
1. **`max_batches = 8`**: at most about 200 candidates however many are duplicates. Job 1: 201
   candidates in 8 batches, PARTIAL.
2. **`except AIError: break`**: the first failed batch (every model in the route failed) ends
   the job. Job 2: 124 candidates, about 5 batches.
3. Job 3 (192 candidates): the 8-batch cap, with the over-ask filling batches.

Why duplicates were high:
1. The prompt excluded only `avoid[:60]`, the first 60 bank headwords in load order, unrelated
   to the level or part of speech.
2. Words the job created were appended after the whole bank, so they **never** reached the
   prompt.
3. The model repeated its favourite words batch after batch, at low default temperatures
   (0.2–0.4).
4. An empty JSON answer counted as a successful batch.
5. The unpaged Supabase read could miss words past 1,000 rows.

Reproduction: `backend/tests/test_phase1_generation_root_cause.py` copies the `main` loop line
for line and drives it with a scripted model. It reproduces:
* Job 1: 8 batches, 200 candidates, 48 new, 152 duplicates; reported 201 / 47 / 154.
* Job 2: stops at batch 6 on the first error; 125 candidates, 15 new; reported 124 / 14.
* Job 3: the 8-batch cap, with rejected entries not counted.
* An overshoot: 33 saved for 30 requested.
* That the job's own words never appear in a prompt.

Status: mocked, 4 passed. The live replay of the old loop on the production model is part of
the blocked benchmark. The permanent fix is implemented and CI-verified on
`fix/vocabulary-generation-target` (unmerged).

## 8. Benchmark comparison and classification

Classification is evidence from run 48598650133 only. It changes nothing in production; Phase 2 has not started.

| Workload | Live evidence | Classification |
|---|---|---|
| Vocabulary generation | Section "Vocabulary generation" | Super VL: **finalist, strongest on the production engine** (100/100 words, 3 failed batches). Bolt: finalist, fastest and cheapest per call, saturates at 64 of 100. Ultra: finalist, best stage-2 quality (91.7), but a 31 s median call. Lightning (current primary): **underperformed** (68.0; 6/12 malformed; engine 45/100, provider_unavailable). Nano Omni: not suitable (JSON 0.11). Inkling Mini/Small and Step 5: inconclusive (see below). |
| AI Coach | 100 for every model except Step 5 (33.3) | No separation; keep current |
| Quiz generation | 1 call per model; no product feature | not classified |
| Reasoning | 8 items; 75 to 100 | not classified |
| Document extraction | Parse endpoint not reached (404) | Parse: UNTESTED (endpoint unknown) |
| Translation | chrF 91.5 / 92.5 / 95.1; 100% language ok | all three acceptable; no evidence to replace Riva |
| TTS | 3/3 valid | Magpie works |
| Speech recognition | Transcribe unavailable (404); Nano Omni WER 4.8% (3 phrases) | Transcribe: UNAVAILABLE; Nano Omni: candidate EXPERIMENTAL |
| Embeddings | 1B MRR 0.807; 8B 0.860 but 4096-d | 8B: candidate EXPERIMENTAL; dimension and re-embed cost |
| Reranking | 8B MRR 0.944; 1B 0.812 | Rerank 8B: candidate EXPERIMENTAL (no product feature; 4 s) |
| Content safety / PII | safety 1.0 (6 inputs); PII endpoint not reached | safety: candidate; PII: UNTESTED |
| Retired group D | HTTP 410 live for all five | RETIRED confirmed |
| MiniMax M3.1 Flash, GLM-5.3-Flash, Kimi K3.1 Pro | no response / 503 on one probe | UNAVAILABLE in this run; retest before any decision |

## 9. Deliverables status

| # | Deliverable | Status |
|---|---|---|
| 1 | Provider inventory | done (section 2) |
| 2 | Exact model identifiers | verified against live `/v1/models` (33 ids); Magpie by NVCF function id |
| 3 | Endpoint availability | done (live results above) |
| 4 | Live API results | done: 528 calls |
| 5 | Benchmark comparison | done for vocabulary, coach, translation, embeddings, reranking, TTS, safety; thin for quiz and reasoning |
| 6 | Sample vocabulary outputs | `backend/benchmarks/phase1/samples/` (8 files) |
| 7 | Duplicate-rate comparison | stage 2 self-duplicates and 100-word engine runs; old-loop replay not meaningful |
| 8 | Token and latency comparison | tokens in results.json; latency corrected in `latency_corrected.json` |
| 9 | Generation stopping root cause | done (section 7) |
| 10 | Recommended production routing | none; Phase 2 decision (evidence above favours reviewing the Lightning primary) |
| 11 | Database and migration risks | done (section 10) |
| 12 | Phase 2 plan | done (section 11) |

### Unresolved blockers and gaps

Superseded by "Phase 1 closure" above, which resolves the Inkling/Step, third-party and specialist-endpoint
questions with targeted runs. What remains is listed under "Unresolved after closure".

## 10. Database and migration risks

* **Embedding dimensions and indexes:** Embed 1B returns 2048 dimensions and fits `vector(2048)`.
  **Embed 8B returned 4096 dimensions live**, so it does not fit the current column without a
  schema change or a requested lower dimension (not tested). pgvector's HNSW and IVFFlat indexes
  accept at most 2,000 dimensions for `vector`. Today there is no index (exact scan, fine at a few
  hundred words). Indexing later needs `halfvec(2048)`, or requested dimensions below 2,000. That is
  a new embedding identity and a full re-embed.
* **Embedding spaces:** 1B and 8B (or a different dimension) are different embedding spaces.
  They must get their own `(embedding_model, embedding_version)`, a full re-embed,
  recalibrated thresholds (`ai/dedup.py` profiles) and an explicit switch of
  `ACTIVE_EMBEDDING_KEY`, never mixed rows. A reversible plan: new rows beside v2, switch,
  keep v2.
* **Generation jobs:** proposed migration 027 (durable jobs) and 028 (word-key repair backups)
  are unapplied. Until 027, job records are lost on every Render redeploy.
* **Shared key:** a benchmark on the production key competes with production for about 40
  requests per minute; use a separate key or a low `max_rpm`.

## 11. Phase 2 plan (to start only after the live benchmark and your approval)

1. Run the benchmark (above), review `report.md` and `samples/`, and spot-check 20 generated
   entries per finalist by hand.
2. Choose models per workload only where a candidate beats the incumbent on its task metric
   with acceptable reliability:
   * vocabulary: generation score and new-word yield in the 100-word run;
   * coach: coach score;
   * translation: chrF and language-check rate;
   * embeddings: recall/MRR, then rerank gain;
   * ASR: WER;
   * parse: CER.
   
   Everything else stays disabled or EXPERIMENTAL.
3. Registry: add verified models with exact ids and keep group D as RETIRED; the history stays.
4. Gateway: capability checks for rerank, parse and ASR (new provider methods); health checks
   that run each model's functional test; actual-model and fallback tracking (already recorded
   per call on the fix branch).
5. Generation: merge or rebase the fix branch (root cause already fixed and tested), then
   re-measure with the chosen primary and fallback.
6. Admin: a Providers & Models view with live health, last success and failure, latency,
   tokens, benchmark scores, primary/fallback, replacement and eligibility; a Benchmark
   section driving this same harness server-side (the key stays on the server).
7. Embeddings: only with explicit authorization, following the reversible plan in section 10.
