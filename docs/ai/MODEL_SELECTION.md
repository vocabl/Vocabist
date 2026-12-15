# Model selection by workload (summary)

The evidence and every figure are in `docs/product/AI_MODEL_AUDIT_PHASE1.md` ("Phase 1 closure" section) and
`backend/benchmarks/phase1/`. Rule: no model is chosen on one metric; quality, yield, latency, valid-output rate, availability and operating
constraints are weighed together.

| Workload | Chosen | Behind it | Not chosen, and why |
|---|---|---|---|
| Bulk vocabulary generation | Inkling 2 Mini (since PR #13: Super VL answered 429 to most calls on the CI key; `PR13_FINAL_RELEASE_READINESS.md`) | Lightning, Super VL (Bolt quarantined) | Ultra: best quality (91.7) but 26 to 31 s per call, kept as an inactive offline tier; Step, Inkling Small, GLM, MiniMax: 54 to 142 s per call; Kimi K3.1 Pro: HTTP 503 Overloaded; Nano Omni: JSON 0.11 |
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

## Ultra re-benchmark (Phase 2, live run 48679888987, 2026-12-11)

Same methodology as Phase 1 (same prompts, `SAMPLE_PLAN`, scorer, judge scheme), each model pinned with its registry request
parameters through the real gateway; 271 provider calls, all HTTP 200, no 429, no timeout. Artifacts:
`backend/benchmarks/phase2/rebench/`. Tool: `backend/tools/ai_ultra_rebench.py`. One run per model: treat differences of a few points
as noise (Super VL scored 97.8 on its first 12 samples in Phase 1 and 87.3 here).

| Model | Score, 12 samples | Score, 30 samples | New unique of 300 | Valid JSON samples | Median / p95 per sample | Tokens per new word | 100-word engine run |
|---|---|---|---|---|---|---|---|
| Nemotron 3 Ultra | 96.8 | 94.9 | 238 | 30/30 | 16.8 s / 32.0 s | 171 | COMPLETED 100/100, 9 calls, 0 failed batches, 226 s; second run (fallback chain, Ultra first) PARTIAL 60/100, saturated |
| Inkling 2 Mini (`reasoning_effort=low`) | 95.4 | 94.2 | 243 | 30/30 | 10.5 s / 15.3 s | 374 | COMPLETED 100/100, 6 calls, 0 failed batches, 106 s |
| Bolt | 94.9 | 87.9 | 163 | 30/30 | 7.8 s / 9.4 s | 183 | PARTIAL 49/100 (saturated) |
| Super VL | 87.3 | 85.7 | 186 | 25/30 | 6.6 s / 9.6 s | 233 | COMPLETED 100/100, 4 of 13 calls failed, 194 s |
| Lightning | 73.2 | 71.3 | 140 | 17/30 | 7.2 s / 10.8 s | 263 | PARTIAL 31/100 (16 failed batches, provider unavailable) |

Engine integrity (all six runs, in-memory copy of the curated library, never a database): 0 curated words changed, every new word
REVIEW and AI_GENERATED, the engine's valid count equals the new words in the repository, duplicates were counted as duplicates
(Ultra pinned run: 70 duplicates, 100 new). Endpoint verification: all five answered the registry request; Ultra with
`enable_thinking=false` used 0 reasoning tokens, without it 35 tokens for the same prompt; Inkling at `low` used 23 to 88.

Answers (evidence: this run plus Phase 1; one run per model, one fixture: A1, IELTS, nouns):

1. **Is Ultra better than Super VL?** On quality, yes: 94.9 against 85.7, and every Ultra sample was valid JSON against 25 of 30.
   Super VL is about 2.5 times faster per sample.
2. **More genuinely new words?** Yes: 238 of 300 against 186. Inkling 2 Mini had 243.
3. **Worth the latency and tokens?** Tokens per new word were lower for Ultra (171 against 233) because Super VL's failed calls
   burn tokens. Latency (16.8 s median) is acceptable for offline bulk jobs and not for interactive requests.
4. **Can the engine reliably complete 100 words?** Not shown. Ultra completed once (0 failed batches) and stopped at 60 as
   "saturated" in a second run (80 in-job duplicates), so 1 of 2. Saturation is the A1/IELTS/noun fixture running out of words, not
   a model failure. Fallback was configured in that second run but never triggered, so **live fallback behaviour was not exercised**.
5. **Role:** experimental, for offline bulk generation, enabled by an admin per job. Not primary, not promoted, still disabled.
   Not production-validated: one benchmark run, two engine runs, one fixture.
6. **Inkling 2 Mini:** matches Ultra on quality (94.2 against 94.9) and new words (243), completed the 100-word run with no failed
   batch in 106 s, but uses about twice the tokens per new word. It is a stronger result than its fallback position implies.
7. **Is the routing order still justified?** Partly. Super VL first rests on its Phase 1 stage 1 score (97.8) and its speed. This run
   scored it below Bolt and Inkling and showed 5 invalid samples and 4 failed engine batches. The data does not support changing
   the order on its own (one run each, and the fallback chain covers Super VL failures), but a repeated comparison of Super VL,
   Bolt and Inkling is the next evidence to collect before the owner decides. `DEFAULT_ROUTING` was not changed.

Limitations: rate-limit behaviour was not observed (no 429 at 20 requests per minute); samples differ between runs (word-set overlap
between a configuration and its repeat was 0.14 to 0.43), so the scores carry sampling noise.
