# Model selection by workload (summary)

The evidence and every figure are in `docs/product/AI_MODEL_AUDIT_PHASE1.md` ("Phase 1 closure" section) and
`backend/benchmarks/phase1/`. Rule: no model is chosen on one metric; quality, yield, latency, valid-output rate, availability and operating
constraints are weighed together.

| Workload | Chosen | Behind it | Not chosen, and why |
|---|---|---|---|
| Bulk vocabulary generation | Nemotron 3.5 Super VL | Bolt, Inkling 2 Mini, Lightning | Ultra: best quality (91.7) but 26 to 31 s per call, kept as an inactive offline tier; Step, Inkling Small, GLM, MiniMax: 54 to 142 s per call; Kimi K3.1 Pro: HTTP 503 Overloaded; Nano Omni: JSON 0.11 |
| Fast generation, enrichment, classification | Bolt | Super VL, Lightning | |
| Advanced reasoning, AI coach, content review | Super VL (unchanged) | Lightning, Bolt | Ultra reasons well but 26 to 31 s per call; coach scores did not separate the models |
| Translation | Riva (baseline kept) | Super VL, Bolt | chrF 91.5 / 95.1 / 92.5 on one reference: not enough to replace the baseline |
| Embeddings | Embed 1B, 2048-d (unchanged) | none (no fallback) | Embed 8B: better retrieval, 4096 dimensions: blocked, see `EMBEDDING_STRATEGY.md` |
| Reranking | not wired | n/a | capability exists; Rerank 8B +0.23 recall@1 at about 4 s per query; no Vocabist workflow needs it |
| TTS | Magpie (unchanged) | none | |
| Vision | Super VL (unchanged) | none | Inkling Mini and Nano Omni: one image each, too little evidence |
| Document parsing, speech recognition, PII | none | n/a | Parse and GLiNER2 hosted formats unverified; Transcribe not hosted |
| Content safety | not wired | n/a | 6 of 6 correct is too small a sample, and no workflow calls it |
| Speaking assessment | Azure (unchanged) | n/a | not an NVIDIA workload; no replacement evaluated |
