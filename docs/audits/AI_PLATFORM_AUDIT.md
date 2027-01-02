# Vocabist — AI Platform & Model Availability Audit

- **Audit date (UTC):** `2027-01-02`
- **Repository baseline:** `origin/main` `0ea95fb` (PRs #57–#67 merged)
- **Evidence basis:** Full read-only inspection of `backend/ai/`, `backend/admin_routes.py`, `apps/admin-web/`, `backend/ai/benchmark_summary.json` (live runs `48598650133`, `48623499103`, `48628250880`), and Backup #6 manifest (`53278619632`). **No live `NVIDIA_API_KEY` inference calls were possible from this VM (no credentials mounted).**
- **Invariants verified:**
  - `CONTENT_AUDIO_TTS` defaults to **`False`** (`backend/server.py:4432-4433`).
  - Zero **Emergent** runtime references remain (only historical note in `backend/ai/MODEL_INVENTORY.md:17-19` and negative test assertions).
  - Protected models (`nemotron-lightning`, `nemotron-bolt`) enforced in `backend/ai/protected_models.py:18-68`.

---

## 1. Configured Providers & Endpoints

| Provider | Env Key | Base URL / Endpoint | Rate Limit / Cost Notes |
|---|---|---|---|
| **NVIDIA Hosted API** | `NVIDIA_API_KEY` | Chat/Embed: `https://integrate.api.nvidia.com/v1` (`NVIDIA_API_BASE_URL`)<br>Rerank: `https://ai.api.nvidia.com/v1` (`NVIDIA_RETRIEVAL_BASE_URL`)<br>TTS (gRPC): `grpc.nvcf.nvidia.com:443` (`NVIDIA_NVCF_GRPC_URI`) | Unverified quote `40 req/min`, `per_model_limits_published: False` (`registry.py:21-28`); `PRICES = {}` (`pricing.py:23`, all costs report `"unavailable"`). |
| **Azure AI Speech** *(sidecar)* | `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` | Short-audio REST API (`backend/ai/speech_assessment.py`) | Max 30s / 1.5 MB, timeout `15.0s`, requires `ffmpeg`. Outside AI Gateway. |

---

## 2. Registered Model Inventory (`backend/ai/registry.py` — 18 Models)

**7 active, 6 experimental (off), 5 retired (HTTP 410). Zero duplicate `model_id`s.**

| Key | Provider Model ID | Status | Timeout | Temp | Notes / Params |
|---|---|---|---|---|---|
| `nemotron-lightning` | `nvidia/nemotron-3.5-lightning-30b-a3b` | **active** *(protected)* | 90s | 0.4 | `enable_thinking: False` |
| `nemotron-bolt` | `nvidia/nemotron-3.5-bolt-e4b` | **active** *(protected, quarantined for `vocabulary_generation`)* | 60s | 0.3 | `enable_thinking: False`; **primary** on `vocabulary_enrichment` & `classification` |
| `nemotron-super-vl` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | **active** | 120s | 0.2 | `enable_thinking: False`; sole vision model |
| `inkling-2-mini` | `thinkingmachines/inkling-2-mini` | **active** | 60s | 0.4 | `reasoning_effort: "low"`, `min_output_tokens: 6000`, `json_mode: True` |
| `nemotron-embed-v2` | `nvidia/nemotron-3.5-embed-1b` | **active** | 30s | — | `2048`-d, `ACTIVE_EMBEDDING_KEY`, no fallback |
| `riva-translate` | `nvidia/riva-translate-4b-instruct-v2` | **active** | 5s | — | user-turn prompt required; language-checked + 4,000-entry 7-day LRU |
| `magpie-tts` | `877104f7-e885-42b9-8de8-f6e4c6303969` (NVCF) | **active** | 20s | — | `Magpie-Multilingual.EN-US.Sofia`, 22.05 kHz WAV, no fallback |
| `nemotron-ultra` | `nvidia/nemotron-3-ultra-550b-a55b` | experimental | 150s | 0.4 | off; not in any route |
| `nemotron-nano-omni` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | experimental | 120s | 0.3 | off; weak generation (58.4) |
| `nemotron-embed-8b` | `nvidia/nemotron-3.5-embed-8b` | experimental | 30s | — | **blocked**: 4096-d vs `vector(2048)` column |
| `nemotron-rerank-1b` | `nvidia/nemotron-3.5-rerank-1b` | experimental | 30s | — | off; `nvidia_retrieval` |
| `nemotron-rerank-8b` | `nvidia/nemotron-3.5-rerank-8b` | experimental | 60s | — | off; `nvidia_retrieval` (MRR 0.944!) |
| `nemotron-content-safety` | `nvidia/nemotron-3.5-content-safety` | experimental | 30s | — | off; no fallback |
| `kimi-k3` | `moonshotai/kimi-k3` | **retired** | — | — | HTTP 410, EOL 2026-10-15 |
| `gpt-oss-20b` | `openai/gpt-oss-20b` | **retired** | — | — | HTTP 410, EOL 2026-11-18 |
| `nemotron-embed` | `nvidia/nemotron-3-embed-1b` | **retired** | — | — | HTTP 410, EOL 2026-11-23 (767 legacy v1 vectors kept, unread) |
| `nemotron-super` | `nvidia/nemotron-3-super-120b-a12b` | **retired** | — | — | HTTP 410, observed 2026-12-02 |
| `muse-glimmer` | `meta/muse-glimmer-30b` | **retired** | — | — | HTTP 410, EOL 2026-11-24 |

---

## 3. Default Task Routing (`backend/ai/router.py:43-97`)

- `vocabulary_generation`: `inkling-2-mini → nemotron-lightning → nemotron-super-vl` (`nemotron-bolt` quarantined since 2026-12-13)
- `vocabulary_enrichment`: `nemotron-bolt → nemotron-super-vl → nemotron-lightning`
- `classification`: `nemotron-bolt → nemotron-lightning`
- `practice_generation`: `nemotron-super-vl → nemotron-bolt → nemotron-lightning`
- `ai_coach`: `nemotron-super-vl → nemotron-lightning → nemotron-bolt`
- `ai_coach_advanced` / `long_document_analysis`: `nemotron-super-vl → nemotron-lightning`
- `advanced_vocabulary_analysis` / `advanced_agentic_task`: `nemotron-super-vl → nemotron-bolt`
- `translation`: `riva-translate → nemotron-super-vl → nemotron-bolt`
- `multimodal_learning`: `nemotron-super-vl` (no fallback)
- `semantic_embedding`: `nemotron-embed-v2` (no fallback)
- `speech_synthesis`: `magpie-tts` (no fallback)
- `content_review`: `nemotron-super-vl → nemotron-lightning → nemotron-bolt`

---

## 4. Findings & Severity

| ID | Severity | Finding | Location |
|---|---|---|---|
| **AI-01** | **HIGH** | **`nemotron-bolt` quarantine scope mismatch:** Quarantined only for `vocabulary_generation` after HTTP 400 `DEGRADED function cannot be invoked` (2026-12-13), yet remains **primary** for `vocabulary_enrichment` and `classification` and fallback in 6 other tasks. | `backend/ai/router.py:43-52, 67, 70` |
| **AI-02** | **HIGH** | **Circuit breaker bypass on non-chat paths:** `run_speech`, `run_embedding`, and `run_rerank` record failures into the breaker but **never check `health.allow_async`** before calling the provider (only `run_chat` does). | `backend/ai/gateway.py:311, 418-615` |
| **AI-03** | **MEDIUM** | **Monitor vs Ping breaker inconsistency:** Scheduled/manual `POST /ai/monitor/{key}/check` does **not** feed the circuit breaker, while `POST /ai/models/{key}/ping` does. | `backend/admin_routes.py:825`, `gateway.py:710, 730` |
| **AI-04** | **MEDIUM** | **Hardcoded protected set in Admin Web:** `settings/page.tsx` hardcodes `new Set(['nemotron-lightning', 'nemotron-bolt'])` instead of reading `m.protected` from backend. | `apps/admin-web/app/(admin)/settings/page.tsx:16, 27, 56-57` |
| **AI-05** | **MEDIUM** | **Misleading Admin UI status badges:** `GET /ai/providers` returns only `AVAILABLE`/`UNKNOWN` (ignores `DEGRADED`/`RATE_LIMITED`); `ProvidersTab` renders `DEGRADED`/`DISABLED` as `unknown` tone. | `admin_routes.py:635-636`, `ai/page.tsx:210` |
| **AI-06** | **LOW** | **Display-name / ID mismatches & stale docs:** `magpie-tts` (UUID vs slug), `nemotron-nano-omni` & `inkling-2-mini` label drift vs `benchmark_summary.json`; `MODEL_INVENTORY.md` lists outdated `vocabulary_generation` chain. | `registry.py`, `benchmark_summary.json`, `MODEL_INVENTORY.md:25-27, 47` |
| **AI-07** | **LOW** | **Missing cost table & env docs:** `pricing.PRICES = {}` (all costs `"unavailable"`); `backend/.env.example` omits `NVIDIA_RETRIEVAL_BASE_URL`, `NVIDIA_NVCF_GRPC_URI`, `AZURE_SPEECH_*`, `AI_PROTECTED_MODELS`, `AI_CIRCUIT_*`, `AI_MONITOR_*`, `AI_TOKEN_BUDGET_*`, `CONTENT_AUDIO_TTS`. | `pricing.py:23`, `backend/.env.example:9` |

---

## 5. Prioritized Recommendations

1. **[P0 — Verify live]** Run read-only `POST /api/admin/ai/models/nemotron-bolt/ping` from an authenticated admin session to confirm whether Bolt's NVIDIA endpoint is healthy or still returning `DEGRADED`. Do not change routing until verified and approved.
2. **[P1 — Reliability]** Check `health.allow_async` before provider calls in `run_speech`, `run_embedding`, and `run_rerank` (with graceful bypass for single-model embeddings/TTS if preferred).
3. **[P1 — Admin accuracy]** Read `m.protected` from backend in `settings/page.tsx`, expose `DEGRADED`/`RATE_LIMITED` in `GET /ai/providers`, and map `DEGRADED`/`DISABLED` to warning/danger badge tones.
4. **[P2 — Hygiene]** Align `MODEL_INVENTORY.md` with `router.py`, reconcile `inkling-2-mini` in `benchmark_summary.json`, and document all AI env vars in `backend/.env.example`.
