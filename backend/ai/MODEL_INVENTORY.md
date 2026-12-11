# Vocabist AI model inventory and routing

> **Updated for Phase 2 (2026-12-10).** The registry in `ai/registry.py` is the authoritative list (18 records:
> 7 active, 6 experimental, 5 retired); this file keeps the original 2026-12-02 verification notes for history.
> Current references: `docs/ai/MODEL_REGISTRY.md`, `docs/ai/TASK_ROUTING.md`, `docs/ai/MODEL_SELECTION.md`.
> Differences from the tables below: **Inkling 2 Mini** is a registered active model (third in the vocabulary
> generation chain, with `reasoning_effort=low` and a 6,000-token output floor); the vocabulary generation,
> enrichment and practice chains now start with Super VL / Bolt instead of Lightning; the six experimental
> records (Ultra, Nano Omni, Embed 8B, Rerank 1B/8B, Content Safety) are off and in no route.

Last verified: 2026-12-02, with live calls through `ai/providers/nvidia.py` using
Vocabist's own prompts. The registry lives in `ai/registry.py`, routing in
`ai/router.py`, and the single entry point is `ai/gateway.py`. No feature calls a
chat, embedding, translation or speech provider directly.

**Provider: NVIDIA-hosted inference only** (one backend-only key, `NVIDIA_API_KEY`).
The former Emergent provider (GPT-5.6 Luna chat, OpenAI `tts-1` speech) was removed
in Vocabist 2.0: its free-tier key returned HTTP 403
`FREE_USER_EXTERNAL_ACCESS_DENIED` outside the Emergent platform.

## Registered models

| Key | Provider model ID | Status | Used for |
|---|---|---|---|
| `nemotron-lightning` | `nvidia/nemotron-3.5-lightning-30b-a3b` | Live (thinking off) | Generation and enrichment primary |
| `nemotron-super-vl` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Live (thinking off) | Visual Capture, AI Coach, reasoning, fallbacks |
| `nemotron-bolt` | `nvidia/nemotron-3.5-bolt-e4b` | Live (thinking off) | Classification, light tasks, fallbacks |
| `inkling-2-mini` | `thinkingmachines/inkling-2-mini` | Live (`reasoning_effort=low`, 6,000-token floor) | Vocabulary generation fallback (added in Phase 2) |
| `nemotron-embed-v2` | `nvidia/nemotron-3.5-embed-1b` | Live | Embeddings (identity v2, 2048-d), no fallback |
| `riva-translate` | `nvidia/riva-translate-4b-instruct-v2` | Live | Translation primary |
| `magpie-tts` | Magpie TTS Multilingual (NVCF function `877104f7-…-f6e4c6303969`) | Live | Generated pronunciation and example audio |
| `kimi-k3` | `moonshotai/kimi-k3` | **Retired**: HTTP 410, EOL 2026-10-15 | none |
| `gpt-oss-20b` | `openai/gpt-oss-20b` | **Retired**: HTTP 410, EOL 2026-11-18 | none |
| `nemotron-super` | `nvidia/nemotron-3-super-120b-a12b` | **Retired**: HTTP 410 | none |
| `muse-glimmer` | `meta/muse-glimmer-30b` | **Retired**: HTTP 410, EOL 2026-11-24 | none |
| `nemotron-embed` | `nvidia/nemotron-3-embed-1b` | **Retired**: HTTP 410, EOL 2026-11-23 | none (767 v1 vectors kept, never read) |

Retired models stay registered so historical usage and stored data still resolve.
`retired=` in the registry makes them unroutable, and persisted admin state or
`prefer_model` cannot override that. The admin API refuses to put them back into
a chain (400) or re-enable them (409).

## Default routing (primary first)

| Task | Chain |
|---|---|
| vocabulary_generation | super-vl, bolt, inkling-2-mini, lightning (was: lightning, super-vl, bolt) |
| vocabulary_enrichment (also `ai_define`) | bolt, super-vl, lightning (was: lightning, bolt, super-vl) |
| practice_generation | super-vl, bolt, lightning (was: lightning, super-vl, bolt) |
| classification | bolt, lightning |
| advanced_vocabulary_analysis | super-vl, bolt |
| long_document_analysis / ai_coach_advanced | super-vl, lightning |
| advanced_agentic_task | super-vl, bolt |
| ai_coach (also "Use it" sentence feedback) | super-vl, lightning, bolt |
| translation | riva, super-vl, bolt |
| multimodal_learning (Visual Capture) | super-vl only (no other NVIDIA vision model passed) |
| semantic_embedding | nemotron-embed-v2 only |
| speech_synthesis | magpie-tts only |

## Speech (Magpie TTS)

- Endpoint: Riva gRPC `SpeechSynthesis.Synthesize` on `grpc.nvcf.nvidia.com:443`,
  gRPC metadata `function-id: 877104f7-e885-42b9-8de8-f6e4c6303969` and
  `authorization: Bearer $NVIDIA_API_KEY`. The OpenAI-style REST paths
  (`integrate.api.nvidia.com/v1/audio/*`) do not serve TTS. No self-hosted NIM is
  needed; the hosted function is part of the NVIDIA API catalog.
- Client: `nvidia-riva-client` (pulls `grpcio`, `protobuf`).
- Output: 16-bit mono LINEAR_PCM at 22.05 kHz, wrapped in WAV by the provider
  (iOS and Android both play WAV). Empty or silent PCM is rejected.
- Voices: `Magpie-Multilingual.EN-US.<Name>` (Sofia and Ray verified). Magpie has no
  en-GB voice; UK pronunciation comes from dictionary recordings or device speech.
- Measured 2026-12-02: "meticulous" → 0.98 s of audio in 2.4 s (cold), "resilient"
  → 0.84 s in 0.28 s, a 48-character sentence → 2.79 s of audio in 0.56 s.
- Audio order in the app: dictionary recording → generated Magpie audio (cached in
  `tts_cache`) → on-device speech (`expo-speech`). The UI labels which one played.

## Translation (Riva Translate 4B Instruct v2)

- Prompt: the instruction must be in the user turn. With the documented system
  message ("You are an expert at translating text from English to X") Riva answered
  in Norwegian or Danish for fr, es, de, hi, ja and zh (re-verified 2026-12-02).
  With the user-turn prompt all six were correct, and hi→en worked too.
- Latency: 24 direct calls took 0.5–3.0 s (streaming first token 0.39 s), with one
  16.5 s outlier on an identical request; one earlier cold start took 96 s. Varying
  temperature/top_p made no difference, so the spikes are on the hosted side. In the
  live gateway run (7 languages) every Riva call exceeded the timeout for about a
  minute and Super VL served all seven correctly in ~0.9 s each. The Riva timeout is
  therefore 5 s: above every healthy call measured, and a slow spell costs ~6 s
  instead of the former 30 s hang.
- Every answer is checked by `ai/language.py` (script + stopword identification). A
  wrong-language or untranslated answer counts as a failed attempt and the next model
  is tried; nothing in the wrong language is returned silently.
- Source language: given, or detected when `auto`. Same-language requests return the
  input without a model call.
- Cache: in-process LRU (4,000 entries, 7-day TTL) keyed on normalized text, source
  and target. Admin calls with an explicit `prefer_model` bypass it.
- Supported targets in the app: hi, es, fr, de, ja, zh, pt, ar (Riva supports 36).

## Candidate evaluation (2026-12-02)

Tasks: 8-word generation, synonyms, CEFR, AI Coach, classification, an
affect/effect reasoning check, translation, and Visual Capture (vision models).

- **Super VL**: passed all text tasks and vision (9/9 expected words); 0.5–7.5 s.
- **Bolt E4B**: passed all text tasks; 0.6–8.6 s.
- **Lightning**: passed everything except the reasoning check (answered "effect");
  6.5 s for generation. Without `enable_thinking=false` it truncated JSON output.
- Not selected: Nano Omni 30B (1 of 8 entries; no vision words), Ultra 550B (503),
  Kimi K3.1 Pro / GLM 5.3 Flash / Mistral Large 4 (60 s timeouts), Step 5 Preview
  (11–45 s), MiniMax M3.1 Flash (truncated, 429), Gemma 3 12B (404).

## Gateway reliability

- Transient errors (429, 5xx, connection) are retried on the same model with
  exponential backoff: 1 retry for chat, 2 for embeddings, which have no fallback.
  Timeouts, malformed, truncated or wrong-language output and 404/410 move straight
  to the next model.
- Timeouts are per model (`ModelSpec.timeout_s`): Riva 5 s, Magpie 20 s,
  embeddings 30 s.
- An auth/config error blocks only that provider for the request.
- Every attempt, including retried ones, is recorded in usage tracking.

## Content scripts

`generate_words.py` and `expand_vocabulary.py` go through
`ai.tasks.vocabulary.generate_rows()` (task `vocabulary_generation`). AI-generated
words always land in REVIEW; the startup word-bank merge is opt-in
(`SEED_WORD_BANK=1`) and also writes REVIEW, never PUBLISHED.

## Runtime state

`ai/state/config.json`, `usage.jsonl` and `jobs/` are runtime data, not tracked in
Git. On Cloud Run they live in `VOCABIST_AI_STATE_DIR=/tmp/vocabist-ai-state`
(per instance, ephemeral).
