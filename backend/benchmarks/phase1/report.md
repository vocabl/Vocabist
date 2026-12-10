# Vocabist AI model benchmark (live, NVIDIA API Catalog)
Run 2026-12-10T16:55:37Z - 2026-12-10T18:29:42Z; base https://integrate.api.nvidia.com/v1; 528 outbound calls; limits {'max_rpm': 20.0, 'max_calls': 1400, 'words_per_sample': 10}.

`GET /v1/models`: HTTP 200, 33 models listed.

## Inventory and endpoint availability

| grp | model | id | publisher | kind | in /v1/models | probe | HTTP | ms | dims | detail |
|---|---|---|---|---|---|---|---|---|---|---|
| A | Nemotron 3.5 Lightning 30B A3B | `nvidia/nemotron-3.5-lightning-30b-a3b` | NVIDIA | chat | yes | AVAILABLE | 200 | 534 |  |  |
| A | Nemotron 3.5 Bolt E4B | `nvidia/nemotron-3.5-bolt-e4b` | NVIDIA | chat | yes | AVAILABLE | 200 | 249 |  |  |
| A | Nemotron 3.5 Super VL 120B A12B | `nvidia/nemotron-3.5-super-vl-120b-a12b` | NVIDIA | chat | yes | AVAILABLE | 200 | 802 |  |  |
| A | Nemotron 3.5 Embed 1B | `nvidia/nemotron-3.5-embed-1b` | NVIDIA | embedding | yes | AVAILABLE | 200 | 174 | 2048 |  |
| A | Riva Translate 4B Instruct v2 | `nvidia/riva-translate-4b-instruct-v2` | NVIDIA | translate | yes | AVAILABLE | 200 | 384 |  |  |
| A | Magpie TTS Multilingual | `nvidia/magpie-tts-multilingual` | NVIDIA | tts | no | DEFERRED | - | - |  | tested by its task below |
| B | Thinking Machines Inkling 2 Mini | `thinkingmachines/inkling-2-mini` | Thinking Machines | chat | yes | AVAILABLE | 200 | 406 |  |  |
| B | Thinking Machines Inkling 2 Small | `thinkingmachines/inkling-2-small` | Thinking Machines | chat | yes | AVAILABLE | 200 | 14489 |  |  |
| B | NVIDIA Nemotron 3.5 Parse | `nvidia/nemotron-3.5-parse` | NVIDIA | parse | no | DEFERRED | - | - |  | tested by its task below |
| B | MiniMax M3.1 Flash | `minimaxai/minimax-m3.1-flash` | MiniMax | chat | yes | NO_RESPONSE | - | 120210 |  | {} |
| B | StepFun Step 5 Preview | `stepfun-ai/step-5-preview` | StepFun | chat | yes | AVAILABLE | 200 | 3201 |  |  |
| B | Z.ai GLM-5.3-Flash | `z-ai/glm-5.3-flash` | Z.ai | chat | yes | NO_RESPONSE | - | 120232 |  | {} |
| B | Nemotron 3 Nano Omni 30B A3B Reasoning | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | NVIDIA | chat | yes | AVAILABLE | 200 | 567 |  |  |
| B | Nemotron 3 Ultra 550B A55B | `nvidia/nemotron-3-ultra-550b-a55b` | NVIDIA | chat | yes | AVAILABLE | 200 | 1597 |  |  |
| C | Moonshot Kimi K3.1 Pro | `moonshotai/kimi-k3.1-pro` | Moonshot AI | chat | yes | SERVER_ERROR | 503 | 15233 |  | {"message": "router policy class \"default\" queue max_wait_ms limit reached (current=1500 |
| C | Nemotron 3.5 Embed 8B | `nvidia/nemotron-3.5-embed-8b` | NVIDIA | embedding | yes | AVAILABLE | 200 | 226 | 4096 |  |
| C | Nemotron 3.5 Rerank 1B | `nvidia/nemotron-3.5-rerank-1b` | NVIDIA | rerank | no | AVAILABLE | 200 | 238 |  |  |
| C | Nemotron 3.5 Rerank 8B | `nvidia/nemotron-3.5-rerank-8b` | NVIDIA | rerank | no | AVAILABLE | 200 | 3585 |  |  |
| C | Nemotron Transcribe | `nvidia/nemotron-transcribe` | NVIDIA | asr | no | DEFERRED | - | - |  | tested by its task below |
| C | Nemotron 3.5 Content Safety | `nvidia/nemotron-3.5-content-safety` | NVIDIA | safety | yes | AVAILABLE | 200 | 342 |  |  |
| C | Fastino GLiNER2 PII | `fastino/gliner2-pii` | Fastino | pii | yes | DEFERRED | - | - |  | tested by its task below |
| D | Kimi K3 | `moonshotai/kimi-k3` | Moonshot AI | chat | no | RETIRED | 410 | 138 |  | {"type": "about:blank", "title": "Gone", "status": 410, "detail": "The model 'moonshotai/k |
| D | GPT-OSS-20B | `openai/gpt-oss-20b` | OpenAI | chat | no | RETIRED | 410 | 96 |  | {"type": "about:blank", "title": "Gone", "status": 410, "detail": "The model 'openai/gpt-o |
| D | Nemotron 3 Embed 1B | `nvidia/nemotron-3-embed-1b` | NVIDIA | embedding | no | RETIRED | 410 | 101 |  | {"type": "about:blank", "title": "Gone", "status": 410, "detail": "The model 'nvidia/nemot |
| D | Nemotron 3 Super 120B A12B | `nvidia/nemotron-3-super-120b-a12b` | NVIDIA | chat | no | RETIRED | 410 | 127 |  | {"type": "about:blank", "title": "Gone", "status": 410, "detail": "The model 'nvidia/nemot |
| D | Muse Glimmer 30B | `meta/muse-glimmer-30b` | Meta | chat | no | RETIRED | 410 | 103 |  | {"type": "about:blank", "title": "Gone", "status": 410, "detail": "The model 'meta/muse-gl |

## Vocabulary generation

Weights: definition 25, example 20, difficulty 15, JSON 15, uniqueness 15, latency/reliability 10. Definition and example blend deterministic checks (50%) with an LLM judge from a different model (50%, first samples only); difficulty blends claimed CEFR, word frequency (wordfreq Zipf) and part of speech.

| model | samples | score | def | ex | diff | json | uniq | lat | new unique | bank dup | self dup | median s | p95 s | tokens | tokens/new word |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `nvidia/nemotron-3-ultra-550b-a55b` | 30 | 91.7 | 1.00 | 0.99 | 0.97 | 1.00 | 0.78 | 0.57 | 235/300 | 27 | 38 | 31.5 | 58.6 | 40760 | 173.4 |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | 30 | 88.6 | 0.99 | 0.94 | 0.98 | 0.75 | 0.70 | 0.86 | 211/300 | 15 | 34 | 10.6 | 14.7 | 42480 | 201.3 |
| `nvidia/nemotron-3.5-bolt-e4b` | 30 | 88.3 | 0.99 | 0.96 | 0.93 | 0.82 | 0.53 | 1.00 | 160/300 | 31 | 55 | 9.1 | 11.9 | 29718 | 185.7 |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | 12 | 68.0 | 0.86 | 0.94 | 0.84 | 0.24 | 0.43 | 0.49 | 52/120 | 5 | 0 | 10.9 | 14.2 | 14782 | 284.3 |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | 12 | 58.4 | 1.00 | 0.52 | 0.90 | 0.11 | 0.13 | 0.58 | 16/120 | 4 | 3 | 1.8 | 8.7 | 11640 | 727.5 |
| `thinkingmachines/inkling-2-mini` | 12 | 0.0 | - | - | - | 0.00 | 0.00 | 0.00 | 0/120 | 0 | 0 | - | - | 28400 | - |
| `thinkingmachines/inkling-2-small` | 12 | 0.0 | - | - | - | 0.00 | 0.00 | 0.00 | 0/120 | 0 | 0 | - | - | 4807 | - |
| `stepfun-ai/step-5-preview` | 12 | 0.0 | - | - | - | 0.00 | 0.00 | 0.00 | 0/120 | 0 | 0 | - | - | 27530 | - |

## Controlled 100-word runs (production engine, in memory, A1 / IELTS / noun)

| model | status | stop | new | candidates | dup | rejected | batches | failed | tokens | s |
|---|---|---|---|---|---|---|---|---|---|---|
| nemotron-super-vl | COMPLETED | target_reached | 100 | 184 | 80 | 0 | 9 | 3 | 28370 | 255.8 |
| nemotron-bolt | PARTIAL | saturated | 64 | 196 | 132 | 0 | 9 | 0 | 16775 | 146.4 |
| nemotron-lightning | PARTIAL | provider_unavailable | 45 | 89 | 27 | 17 | 4 | 10 | 31633 | 385.7 |

Old loop replay (nemotron-lightning): FAILED, new 0 of 100, candidates 0, duplicates 0, batches 1.

## Other text workloads (0-100)

| model | AI coach | quiz | reasoning | flashcards* | vision recall |
|---|---|---|---|---|---|
| nemotron-lightning | 100.0 | 50.0 | 75.0 | 100.0 | - |
| nemotron-bolt | 100.0 | 50.0 | 100.0 | 100.0 | - |
| nemotron-super-vl | 100.0 | 100.0 | 100.0 | 100.0 | 1.00 |
| bench:thinkingmachines/inkling-2-mini | 100.0 | 100.0 | 100.0 | 100.0 | 1.00 |
| bench:thinkingmachines/inkling-2-small | 100.0 | 100.0 | 100.0 | 100.0 | 1.00 |
| bench:stepfun-ai/step-5-preview | 33.3 | 0.0 | 100.0 | 100.0 | 0.00 |
| bench:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning | 100.0 | 94.4 | 75.0 | 100.0 | 1.00 |
| bench:nvidia/nemotron-3-ultra-550b-a55b | 100.0 | 50.0 | 100.0 | 100.0 | - |

*flashcards: prospective workload (no Vocabist feature yet).

## Translation (6 sentences x fr/es/de, chrF vs one reference)

| model | chrF | target language ok | median ms | errors |
|---|---|---|---|---|
| riva-translate | 91.5 | 100.0% | 3006 | 0 |
| nemotron-bolt | 92.5 | 100.0% | 2991 | 0 |
| nemotron-super-vl | 95.1 | 100.0% | 2997 | 0 |

## Embeddings ({'documents': 271, 'queries': 60, 'task': 'find the word whose definition fits an example sentence with the word blanked'})

| model | dims | recall@1 | recall@5 | MRR | doc ms | query ms |
|---|---|---|---|---|---|---|
| nvidia/nemotron-3.5-embed-1b | 2048 | 0.667 | 0.983 | 0.807 | 3005.5613549993723 | 3023.3305410001776 |
| nvidia/nemotron-3.5-embed-8b | 4096 | 0.767 | 0.983 | 0.86 | 2985.8721890004745 | 3422.0783999999185 |

## Reranking (top 20 from embed-1b)

| model | recall@1 | recall@5 | MRR | median ms |
|---|---|---|---|---|
| embed-1b (no rerank) | 0.667 | 0.983 | 0.807 | - |
| nvidia/nemotron-3.5-rerank-1b | 0.7 | 0.967 | 0.812 | 225 |
| nvidia/nemotron-3.5-rerank-8b | 0.9 | 1.0 | 0.944 | 3941 |

## Specialist endpoints

- `nvidia/nemotron-3.5-parse`: {'task': 'document_parse', 'cer': None, 'terms_found': []}
  - tried chat-image_url: HTTP 404 {"_text": "404 page not found\n"}
  - tried chat-img-tag-markdown: HTTP 404 {"_text": "404 page not found\n"}
- `nvidia/nemotron-3.5-content-safety`: {'task': 'content_safety', 'accuracy': 1.0, 'http': [200]}
- `fastino/gliner2-pii`: {'task': 'pii', 'recall': None}
  - tried chat: HTTP 422 {"error": {"message": "invalid extraction request; check model, messages, labels and parameters"}}
  - tried integrate-infer: HTTP 404 {"_text": "404 page not found\n"}
  - tried ai-nlp: HTTP 404 {"_text": "404 page not found\n"}
- `magpie-tts`: {'task': 'tts'}
- `asr:nvidia/nemotron-transcribe`: {'task': 'asr', 'model_id': 'nvidia/nemotron-transcribe', 'wer': None, 'general_llm': False}
- `asr:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`: {'task': 'asr', 'model_id': 'nvidia/nemotron-3-nano-omni-30b-a3b-reasoning', 'wer': 0.04766666666666666, 'general_llm': True}
