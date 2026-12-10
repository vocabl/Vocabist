# Vocabist AI model audit and benchmark: Phase 1

Branch `audit/ai-model-benchmark-phase1` (from `fix/vocabulary-generation-target`, so it
measures the current gateway with per-call token accounting). Nothing here changes production
routing, the registry, stored embeddings, the review queue or any database.

## Status: live benchmark BLOCKED (no API credentials available to CI)

The live harness is built and its full orchestration passed a mocked end-to-end run in CI
(run 48581123807, job `mocked`). The live job then stopped before making any call:

* the repository has no `NVIDIA_API_KEY` Actions secret. The existing NVIDIA pre-review
  workflow on `main` logged "NVIDIA_API_KEY secret is not set" in each of its last three runs
  (48467090785, 48262595661, 47823828465), so no workflow here has ever had the key;
* the only key is in the Render production environment, which this audit must not and
  cannot read;
* the sandbox has no network route to `integrate.api.nvidia.com` or `build.nvidia.com`.

**No model in this report has been tested live.** Every live column is BLOCKED or NOT
TESTED. No benchmark score, latency, token figure or quality result has been produced or is
reported. Model statements below come from NVIDIA's public catalogue pages (cited) or from the
repository, and are labelled as such.

### To run it

1. Add an Actions secret `NVIDIA_API_KEY` (Settings → Secrets and variables → Actions).
   Prefer a **separate key** from the production one: the free tier limit (about 40 requests
   per minute per key) is shared, and the run defaults to 20 requests per minute.
2. Re-run workflow run 48581123807 ("Re-run all jobs"), or push a change to
   `backend/benchmarks/phase1/RUN` on this branch. It needs about 30–60 minutes and at most
   1,400 calls, then uploads the `ai-model-benchmark` artifact (results.json, report.md,
   calls.json, samples/).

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

| Grp | Model | Identifier | Source of the id | Publisher | Kind | Catalogue notes | Live |
|---|---|---|---|---|---|---|---|
| A | Nemotron 3.5 Lightning 30B A3B | `nvidia/nemotron-3.5-lightning-30b-a3b` | registry (verified live 2026-12-02 per MODEL_INVENTORY.md) | NVIDIA | chat | production primary for generation | BLOCKED |
| A | Nemotron 3.5 Bolt E4B | `nvidia/nemotron-3.5-bolt-e4b` | registry | NVIDIA | chat | light tasks, fallback | BLOCKED |
| A | Nemotron 3.5 Super VL 120B A12B | `nvidia/nemotron-3.5-super-vl-120b-a12b` | registry | NVIDIA | chat + vision | coach, review, visual capture | BLOCKED |
| A | Nemotron 3.5 Embed 1B | `nvidia/nemotron-3.5-embed-1b` | registry | NVIDIA | embedding | 2048-d, dynamic dimensions supported ([support matrix](https://docs.nvidia.com/nim/nemo-retriever/embedding/latest/support-matrix.html)) | BLOCKED |
| A | Riva Translate 4B Instruct v2 | `nvidia/riva-translate-4b-instruct-v2` | registry | NVIDIA | translation | | BLOCKED |
| A | Magpie TTS Multilingual | NVCF function `877104f7-e885-42b9-8de8-f6e4c6303969` | registry | NVIDIA | TTS (gRPC) | not a chat model id | BLOCKED |
| B | Inkling 2 Mini | `thinkingmachines/inkling-2-mini` | catalogue slug ([page](https://build.nvidia.com/thinkingmachines/inkling-2-mini)) | Thinking Machines | chat + vision | 26B total / 5B active MoE, up to 1M context ([NeMo docs](https://docs.nvidia.com/nemo/automodel/model-coverage/vision-language-models/thinkingmachines/Inkling-2-Mini)) | BLOCKED |
| B | Inkling 2 Small | `thinkingmachines/inkling-2-small` | catalogue slug ([page](https://build.nvidia.com/thinkingmachines/inkling-2-small)) | Thinking Machines | chat + vision | separately listed; 594B total / 17B active, adjustable reasoning effort ([model card](https://build.nvidia.com/thinkingmachines/inkling-2-small/modelcard)) | BLOCKED |
| B | Nemotron 3.5 Parse | `nvidia/nemotron-3.5-parse` | catalogue slug ([page](https://build.nvidia.com/nvidia/nemotron-3.5-parse)) | NVIDIA | document parser | page image → text, tables, layout, bounding boxes; the API reference mentions one PNG/JPEG per request ([API ref](https://build.nvidia.com/nvidia/nemotron-3.5-parse/apireference)) | BLOCKED |
| B | MiniMax M3.1 Flash | `minimaxai/minimax-m3.1-flash` | catalogue slug ([page](https://build.nvidia.com/minimaxai/minimax-m3.1-flash)) | MiniMax | chat + vision | coding / agentic MoE, 1M context | BLOCKED |
| B | Step 5 Preview | `stepfun-ai/step-5-preview` | catalogue slug ([page](https://build.nvidia.com/stepfun-ai/step-5-preview/modelcard)) | StepFun | chat + vision | preview; agentic, finance focus | BLOCKED |
| B | GLM-5.3-Flash | `z-ai/glm-5.3-flash` | NVIDIA code sample ([build page](https://build.nvidia.com/z-ai/glm-5-3-flash/build)) | Z.ai | chat + vision | page lists structured output and reasoning, Free Endpoint available ([page](https://build.nvidia.com/z-ai/glm-5-3-flash)) | BLOCKED |
| B | Nemotron 3 Nano Omni 30B A3B Reasoning | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | catalogue slug ([page](https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning)) | NVIDIA | omni (text, image, audio, video) | also a candidate for transcription | BLOCKED |
| B | Nemotron 3 Ultra 550B A55B | `nvidia/nemotron-3-ultra-550b-a55b` | NVIDIA code sample ([build page](https://build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/build)) | NVIDIA | chat (reasoning) | frontier-scale | BLOCKED |
| C | Kimi K3.1 Pro | `moonshotai/kimi-k3.1-pro` | catalogue slug ([page](https://build.nvidia.com/moonshotai/kimi-k3_1-pro/build)); a third-party guide uses the same name | Moonshot AI | chat | **risk:** a forum user reports the Free Endpoint works in the playground but returns an authorization error over the API ([forum](https://forums.developer.nvidia.com/t/requesting-public-api-endpoints-access-for-kimi-k3-1-pro-nvidia-nim/390467)) | BLOCKED |
| C | Nemotron 3.5 Embed 8B | `nvidia/nemotron-3.5-embed-8b` | catalogue slug | NVIDIA | embedding | 2048-d like Embed 1B ([support matrix](https://docs.nvidia.com/nim/nemo-retriever/embedding/latest/support-matrix.html)); catalogue shows Free Endpoint | BLOCKED |
| C | Nemotron 3.5 Rerank 1B | `nvidia/nemotron-3.5-rerank-1b` | catalogue slug ([API ref](https://build.nvidia.com/nvidia/nemotron-3_5-rerank-1b/apireference)) | NVIDIA | reranking | query + passages, 10,240-token pair limit | BLOCKED |
| C | Nemotron 3.5 Rerank 8B | `nvidia/nemotron-3.5-rerank-8b` | catalogue slug | NVIDIA | reranking | **risk:** forum report of HTTP 404 for both rerankers through a common client ([forum](https://forums.developer.nvidia.com/t/404-not-found-when-using-nvidia-nemotron-3-5-rerank-8b-and-1b-with-nvidiarerank-in-langchain/391205)); the harness tries three documented URL forms | BLOCKED |
| C | Nemotron Transcribe | `nvidia/nemotron-transcribe` (catalogue slug); model `Nemotron-3.5-Transcribe-30B-A4B` | [model card](https://build.nvidia.com/nvidia/nemotron-transcribe/modelcard) | NVIDIA | speech recognition | NIM docs: HTTP `/v1/audio/transcriptions` ([docs](https://docs.nvidia.com/nim/speech/latest/reference/api-references/asr/index.html)); a catalogue listing shows it as "Downloadable", so a hosted free endpoint is **not confirmed** | BLOCKED |
| C | Nemotron 3.5 Content Safety | `nvidia/nemotron-3.5-content-safety` | catalogue slug ([API ref](https://build.nvidia.com/nvidia/nemotron-3.5-content-safety/apireference)) | NVIDIA | moderation | Gemma-3-4B based, multilingual, multimodal | BLOCKED |
| C | GLiNER2 PII | `fastino/gliner2-pii` | catalogue slug ([model card](https://build.nvidia.com/fastino/gliner2-pii/modelcard)) | Fastino | PII detection | 42 entity types, 7 languages, 16,384-character limit | BLOCKED |
| D | Kimi K3 | `moonshotai/kimi-k3` | registry | Moonshot AI | chat | retired in registry: HTTP 410, end of life 2026-10-15 | BLOCKED |
| D | GPT-OSS-20B | `openai/gpt-oss-20b` | registry | OpenAI | chat | retired: HTTP 410, end of life 2026-11-18 | BLOCKED |
| D | Nemotron 3 Embed 1B | `nvidia/nemotron-3-embed-1b` | registry | NVIDIA | embedding | retired: HTTP 410, end of life 2026-11-23 (767 v1 vectors kept) | BLOCKED |
| D | Nemotron 3 Super 120B A12B | `nvidia/nemotron-3-super-120b-a12b` | registry | NVIDIA | chat | retired: HTTP 410 observed 2026-12-02 | BLOCKED |
| D | Muse Glimmer 30B | `meta/muse-glimmer-30b` | registry | Meta | chat + vision | retired: HTTP 410, end of life 2026-11-24 | BLOCKED |

Rate limits and quota: on the free tier NVIDIA documents rate limits, not per-token billing. The
limit is up to about 40 requests per minute for most models and is not unlimited. NVIDIA staff
state the limits vary by model and are not published
([catalogue](https://build.nvidia.com/search?label=BioNemo,NIM,DNA%20Generation),
[forum](https://forums.developer.nvidia.com/t/request-more-4-000-credits-option-on-build-nvidia-com/344567)).
A Free Endpoint badge is therefore treated as "may be callable, at an unpublished rate", not
as guaranteed availability. Cost per token: none published for the free endpoints, so no cost
estimate is given.

Deprecation: the five group D models are retired in the repository on the basis of HTTP 410
answers recorded in late 2026. That still needs live re-confirmation (BLOCKED).

## 4–6. Benchmark design (ready; results BLOCKED)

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

| Workload | Live evidence | Classification |
|---|---|---|
| Vocabulary generation | none (BLOCKED) | keep current production (Lightning, Super VL, Bolt); no candidate classified |
| AI Coach (tutor-like) | none | keep current |
| Quiz generation | none; no product feature | not applicable yet |
| Reasoning | none | not classified |
| Document extraction | none; Parse is the only document parser candidate | Parse: candidate SPECIALIST, untested |
| Translation | none | keep Riva Translate → Super VL → Bolt |
| TTS | none | keep Magpie |
| Speech recognition | none; Transcribe hosted endpoint unconfirmed | Transcribe: candidate SPECIALIST, untested |
| Embeddings | none | keep Embed 1B (v2); Embed 8B candidate, untested |
| Reranking | none; no product feature | candidates, untested |
| Retired group D | repository records only | RETIRED (unchanged) |

Without live evidence no model is RECOMMENDED PRIMARY, RECOMMENDED FALLBACK or EXPERIMENTAL,
and none is BLOCKED or UNSUPPORTED on the basis of a test. Every group B and C model is
**NOT TESTED** (credentials).

## 9. Deliverables status

| # | Deliverable | Status |
|---|---|---|
| 1 | Provider inventory | done (section 2) |
| 2 | Exact model identifiers | catalogue/registry ids listed; live verification BLOCKED |
| 3 | Endpoint availability | BLOCKED |
| 4 | Live API results | BLOCKED (0 live calls) |
| 5 | Benchmark comparison | BLOCKED (harness ready, mocked-verified) |
| 6 | Sample vocabulary outputs | BLOCKED (will be in `samples/`) |
| 7 | Duplicate-rate comparison | BLOCKED (live); reproduction of the reported rates done (mocked) |
| 8 | Token and latency comparison | BLOCKED |
| 9 | Generation stopping root cause | done (section 7) |
| 10 | Recommended production routing | keep current until the benchmark runs |
| 11 | Database and migration risks | done (below) |
| 12 | Phase 2 plan | done (below) |

## 10. Database and migration risks

* **Embedding dimensions and indexes:** Embed 1B and 8B are both 2048-d, so `vector(2048)`
  fits without a schema change. But pgvector's HNSW and IVFFlat indexes accept at most 2,000
  dimensions for `vector`. Today there is no index (exact scan, fine at a few hundred words).
  Indexing later needs `halfvec(2048)`, or requested dimensions below 2,000 (both models
  support dynamic dimensions). That is a new embedding identity and a full re-embed.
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
