# Vocabist — NVIDIA Official Model Catalogue & Benchmark

- **Audit date (UTC):** `2027-01-02`
- **Historical Vocabist benchmark basis:** `backend/ai/benchmark_summary.json` (live GitHub Actions runs `48598650133` [528 calls], `48623499103` [56 calls], `48628250880` [20 calls], dated `2026-12-10`, max 20 RPM).
- **Live `NVIDIA_API_KEY` note:** No `NVIDIA_API_KEY` is mounted in this VM; **no new live inference calls were fabricated.** All new candidates below are documented from official NVIDIA `build.nvidia.com` / NGC / Hugging Face model cards retrieved `2027-01-02`.

---

## 1. Existing Benchmarked Models (`backend/ai/benchmark_summary.json` — 26 Models)

| Model ID | Availability | Key Metric (Vocabist Benchmark) | Audit Verdict |
|---|---|---|---|
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | `AVAILABLE` | `vocabulary_generation_score = 88.6` (30 samples); passed vision (9/9) | **Best overall active model** (AI Coach, Practice, Vision, Content Review) |
| `nvidia/nemotron-3.5-bolt-e4b` | `AVAILABLE` | `vocabulary_generation_score = 88.3` (30 samples) | Strong fast model; **verify live HTTP 400 `DEGRADED` status** (quarantined for `vocabulary_generation` since `2026-12-13`) |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | `AVAILABLE` | `vocabulary_generation_score = 68.0` (12 samples, stage1) | Protected active fallback; keep `enable_thinking: False` |
| `nvidia/nemotron-3-ultra-550b-a55b` | `AVAILABLE` | `vocabulary_generation_score = 91.7` (30 samples) | Highest generation score (experimental/off; slow 150s timeout) |
| `nvidia/riva-translate-4b-instruct-v2` | `AVAILABLE` | `translation_chrf = 91.5` (18 sentences, fr/es/de) | **Best translation primary** (user-turn prompt + 5s timeout + Super VL fallback) |
| `nvidia/nemotron-3.5-embed-1b` | `AVAILABLE` | `retrieval_mrr = 0.807` (60 queries / 271 defs) | **Active embedding primary** (2048-d matches `pgvector` schema) |
| `nvidia/nemotron-3.5-embed-8b` | `AVAILABLE` | `retrieval_mrr = 0.860` (60 queries / 271 defs) | Better MRR (+0.053), **blocked** by 4096-d vs `vector(2048)` column |
| `nvidia/nemotron-3.5-rerank-8b` | `AVAILABLE` | `rerank_mrr = 0.944` (top 20 of embed-1b) | **Huge retrieval win** (+0.137 MRR); currently experimental/off |
| `nvidia/nemotron-3.5-rerank-1b` | `AVAILABLE` | `rerank_mrr = 0.812` (top 20 of embed-1b) | Marginal lift (+0.005 MRR over embed-1b alone) |
| `nvidia/nemotron-3.5-content-safety` | `AVAILABLE` | `accuracy = 1.0` (6 inputs) | Experimental/off; promising safety pre-filter |
| `nvidia/magpie-tts-multilingual` | `AVAILABLE` | `valid_audio_rate = 1.0` (3 sentences) | Active gRPC TTS (keep `CONTENT_AUDIO_TTS=False` per invariant) |
| `thinkingmachines/inkling-2-mini` | `AVAILABLE` | `0.0` (stage1 without reasoning floor; active in Phase 2 w/ 6k floor) | Needs re-benchmark with Phase 2 params (`reasoning_effort=low`, `min_output_tokens=6000`) |
| `thinkingmachines/inkling-2-small` | `AVAILABLE` | `0.0` (stage1) | Not routed |
| `stepfun-ai/step-5-preview` | `AVAILABLE` | `0.0` (stage1; 11–45s slow) | Not recommended |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | `AVAILABLE` | `58.4` (stage1) | Weak for vocabulary generation |
| `minimaxai/minimax-m3.1-flash`, `z-ai/glm-5.3-flash` | `NO_RESPONSE` | — | Do not route |
| `moonshotai/kimi-k3.1-pro` | `SERVER_ERROR` | — | Do not route |
| `fastino/gliner2-pii`, `nvidia/nemotron-3.5-parse`, `nvidia/nemotron-transcribe` | `DEFERRED` | — | Deferred |
| `kimi-k3`, `gpt-oss-20b`, `nemotron-embed` (v1), `nemotron-super`, `muse-glimmer` | `RETIRED` | HTTP 410 | Permanently unroutable |

---

## 2. Current Official NVIDIA Catalogue Research (`2027-01-02`)

| Model | Official Model ID | Params / Architecture | Free API Endpoint (`build.nvidia.com`) | License / Commercial | Vocabist Fit |
|---|---|---|---|---|---|
| **Nemotron 3.5 Lightning 30B A3B** | `nvidia/nemotron-3.5-lightning-30b-a3b` | 30B total / 3B active MoE (Mamba-2 + MoE + Attention, NVFP4) | Yes (free serverless trial, rate-limited) | Commercial-ready | Already **active & protected**; keep for fallback/classification/fast agents |
| **Nemotron 3.5 Bolt E4B** | `nvidia/nemotron-3.5-bolt-e4b` | ~4 GB SLM post-trained from Gemma-4-E4B-it, 65K ctx | Yes (free serverless trial) | Check Gemma-4 base terms for self-hosting | Already **active & protected**; verify live health after 2026-12-13 `DEGRADED` |
| **Nemotron 3.5 Super VL 120B A12B** | `nvidia/nemotron-3.5-super-vl-120b-a12b` | 120B total / 12B active MoE + C-RADIO vision, **1M ctx** | Yes (free serverless trial) | **OpenMDW-1.1** (commercial & non-commercial) | **Best active flagship** for AI Coach, Practice, Vision, Content Review |
| **Nemotron 3.5 Decision 8B** *(NEW — released `2026-12-15`)* | `nvidia/nemotron-3.5-decision-8b` | 8B compact post-trainable System-1 decision model | **Yes** (`build.nvidia.com/nvidia/nemotron-3.5-decision-8b`) | **Commercial & non-commercial** | **Top NEW candidate!** Purpose-built for categorical choices, yes/no probabilities, and rubric scores — ideal for **routing, content-review triage, distractor sanity scoring, and escalation** before calling 120B Super VL! |
| **Llama 3.1 Nemotron Safety Guard 8B v3** | `nvidia/llama-3.1-nemotron-safety-guard-8b-v3` | 8B multilingual (Llama-3.1-8B-Instruct base, **9 languages incl. Hindi**, 23 safety categories) | **Yes** (`build.nvidia.com/nvidia/llama-3_1-nemotron-safety-guard-8b-v3`) | **Commercial-ready** | Strong candidate for **Community moderation & Raman input/output safety** (English + Hindi) |
| **Nemotron 3.5 Bolt 74B-A9B** | `nvidia/nemotron-3.5-bolt-74b-a9b` | 74B total / 9B active (compressed from Super VL via Star Elastic) | Self-host/NGC (verify serverless availability) | NVIDIA / OpenMDW | Mid-tier alternative between Lightning 30B and Super VL 120B |
| **Parakeet TDT 0.6B v3** | `nvidia/parakeet-tdt-0.6b-v3` | 0.6B ASR (local/edge capable) | Open weights (HF) | Permissive | Future offline/low-cost ASR candidate (separate from TTS invariant) |

### NVIDIA Build Free Tier — Production Restrictions
- NVIDIA replaced credit pools on `build.nvidia.com` with **per-model trial rate limits** (typically ~40 RPM depending on model/account).
- **Important production constraint:** Free serverless `build.nvidia.com` endpoints have **no SLA** and are intended for prototyping/development. Higher RPM and production SLAs require paid NVIDIA NIM deployment or dedicated enterprise endpoints.

---

## 3. Recommended Best Model Per Task (No Production Change Made)

| Task | Recommended Primary | Recommended Fallback(s) | Why |
|---|---|---|---|
| **AI Coach / Practice / Content Review** | `nemotron-super-vl` | `nemotron-lightning`, `nemotron-bolt` | Highest active score (88.6), 1M ctx, OpenMDW-1.1 |
| **Visual Capture (multimodal)** | `nemotron-super-vl` | *(none)* | Only model passing vision benchmark (9/9) |
| **Vocabulary Generation** | `nemotron-super-vl` *(or `nemotron-ultra` for offline batches if latency acceptable)* | `inkling-2-mini` (re-benchmark!), `nemotron-lightning` | Avoids `nemotron-bolt` quarantine until live-verified |
| **Translation (en ↔ hi/es/fr/de/ja/zh/pt/ar)** | `riva-translate` (5s timeout, user-turn prompt) | `nemotron-super-vl`, `nemotron-bolt` | 91.5 chrF, script/language verified |
| **Semantic Embeddings** | `nemotron-embed-v2` (2048-d) | *(none)* | Matches `pgvector(2048)` schema (0.807 MRR) |
| **Retrieval Reranking (future)** | `nemotron-rerank-8b` | `nemotron-rerank-1b` | **+0.137 MRR jump** (`0.807 → 0.944`) |
| **Triage / Classification / Escalation (future pilot)** | `nemotron-3.5-decision-8b` *(benchmark first)* | `nemotron-bolt`, `nemotron-lightning` | Purpose-built for rubric/boolean/routing probabilities |
| **Multilingual Content Safety (future pilot)** | `llama-3.1-nemotron-safety-guard-8b-v3` | `nemotron-3.5-content-safety` | Covers **English + Hindi** (23 categories) |
| **Speech Synthesis (TTS)** | `magpie-tts` *(kept OFF)* | — | **`CONTENT_AUDIO_TTS` remains `False`** |
