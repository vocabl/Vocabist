# Vocabist AI model inventory and routing

Last verified: 2026-12-02, with live calls through `ai/providers/nvidia.py` using
Vocabist's own prompts (JSON validity plus content rules). The registry lives in
`ai/registry.py`, routing in `ai/router.py`, and the single entry point is
`ai/gateway.py`. No feature calls a chat or embedding provider directly.

## Registered models

| Key | Provider model ID | Status | Used for |
|---|---|---|---|
| `nemotron-lightning` | `nvidia/nemotron-3.5-lightning-30b-a3b` | Live (thinking off) | Generation and enrichment primary |
| `nemotron-super-vl` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | Live (thinking off) | Visual Capture, reasoning tasks, fallbacks |
| `nemotron-bolt` | `nvidia/nemotron-3.5-bolt-e4b` | Live (thinking off) | Classification, light tasks, fallbacks |
| `nemotron-embed-v2` | `nvidia/nemotron-3.5-embed-1b` | Live | Embeddings (identity v2, 2048-d), no fallback |
| `riva-translate` | `nvidia/riva-translate-4b-instruct-v2` | Live | Translation primary |
| `emergent-luna` | Emergent `gpt-5.6-luna` | Not verifiable locally* | AI Coach primary, last-resort fallback |
| `kimi-k3` | `moonshotai/kimi-k3` | **Retired**: HTTP 410, EOL 2026-10-15 | none |
| `gpt-oss-20b` | `openai/gpt-oss-20b` | **Retired**: HTTP 410, EOL 2026-11-18 | none |
| `nemotron-super` | `nvidia/nemotron-3-super-120b-a12b` | **Retired**: HTTP 410 | none |
| `muse-glimmer` | `meta/muse-glimmer-30b` | **Retired**: HTTP 410, EOL 2026-11-24 | none |
| `nemotron-embed` | `nvidia/nemotron-3-embed-1b` | **Retired**: HTTP 410, EOL 2026-11-23 | none (767 v1 vectors kept) |

\* `emergentintegrations` has no Python 3.14 build, so Emergent calls fail locally
with `configuration_error`. Every route therefore also has at least one verified
NVIDIA model (enforced by `tests/test_ai_reliability.py`).

Retired models stay registered so historical usage and stored data still resolve.
`retired=` in the registry makes them unroutable, and persisted admin state or
`prefer_model` cannot override that. The admin API also refuses to put them
back into a chain (400) or re-enable them (409).

## Default routing (primary first)

| Task | Chain |
|---|---|
| vocabulary_generation | lightning, super-vl, bolt, luna |
| vocabulary_enrichment (also `ai_define`) | lightning, bolt, super-vl, luna |
| practice_generation | lightning, super-vl, bolt, luna |
| classification | bolt, lightning, luna |
| advanced_vocabulary_analysis | super-vl, bolt, luna |
| long_document_analysis / ai_coach_advanced | super-vl, lightning, luna |
| advanced_agentic_task | super-vl, bolt, luna |
| ai_coach | luna, super-vl, lightning |
| translation | riva, super-vl, bolt |
| multimodal_learning (Visual Capture) | super-vl, luna |
| semantic_embedding | nemotron-embed-v2 only |

## Candidate evaluation (2026-12-02)

Tasks: 8-word generation, synonyms, CEFR, AI Coach, classification, an
affect/effect reasoning check, translation, and Visual Capture (vision models).

- **Super VL**: passed all text tasks and vision (9/9 expected words); 0.5–7.5 s.
- **Bolt E4B**: passed all text tasks; 0.6–8.6 s.
- **Lightning**: passed everything except the reasoning check (answered "effect");
  6.5 s for generation. **Without `enable_thinking=false` it truncated** on
  generation, coach and classification, and leaked "Here's a thinking process"
  into plain-text output. The old "detailed thinking off" system prompt does not
  switch reasoning off on 3.5 models.
- Not selected:
  - Nano Omni 30B: generation produced 1 of 8 entries; vision returned no words.
  - Ultra 550B: 503 "overloaded" and timeouts.
  - Kimi K3.1 Pro, GLM 5.3 Flash, Mistral Large 4: 60 s timeouts, including on one-field tasks.
  - Step 5 Preview: correct but 11–45 s.
  - MiniMax M3.1 Flash: generation truncated, and it hit a 429.
  - Gemma 3 12B: 404, not deployed despite being listed.

## Translation prompt

Riva ignores instructions sent as a system message. With the old prompt it
answered in Arabic or Chinese for French, Spanish, German and Hindi requests.
`prompts.translate_user()` puts the instruction in the user turn and maps ISO
codes to language names; all four languages then translate correctly.

## Gateway reliability

- Transient errors (429, 5xx, connection) are retried on the same model with
  exponential backoff: 1 retry for chat, 2 for embeddings, which have no fallback.
  Timeouts, malformed or truncated output and 404/410 move straight to the next model.
- Timeouts are per model (`ModelSpec.timeout_s`): 30 s for embeddings and for Riva,
  where one cold start took 96 s against 0.7–1.5 s when warm, so translation fails
  over to Super VL instead of hanging.
- `finish_reason=length` on JSON calls is reported as truncation.
- Every attempt, including retried ones, is recorded in usage tracking.

## Outside the gateway

- Text-to-speech (`server.make_tts`) uses Emergent `OpenAITextToSpeech` (`tts-1`).
  The gateway has no TTS capability and no TTS model is among the configured
  NVIDIA models, so it is unchanged. Previously generated audio is served from
  `tts_cache`.
- Offline admin scripts `generate_words.py` and `expand_vocabulary.py` call
  Emergent Luna directly. They are not production request paths.
