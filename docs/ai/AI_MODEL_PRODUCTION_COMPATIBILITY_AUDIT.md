# AI model production compatibility audit (2026-12-13)

Branch `audit/ai-model-compat` (not merged, not deployed). Nothing in production was changed: no routing, model
enablement, budget, scheduler, embedding identity, migration or data. No customer data was used and no
customer-facing content was generated.

## Evidence used

| Evidence | What it is |
|---|---|
| **Live probe** [run 49132043792](https://github.com/vocabl/Vocabist/actions/runs/49132043792) (2026-12-13 16:08 UTC) | `tools/ai_model_compat_probe.py`. The real provider adapter was called directly with the CI key: no gateway, no database, no Vocabist state, no budget ledger. **41 calls** (cap 48), **13,108 provider-reported tokens** (embeddings), artifact `ai-model-compat` with every sanitised payload. A mocked job ran first. |
| Render deployments (GitHub Deployments API, environment `main - vocabist-api-staging`) | Production runs **`e8c3c14`** (PR #6, deployed 2026-12-12 16:45 UTC). PRs #7, #8 and #9 were merged with `[skip render]` and are **not deployed**. |
| Phase 1 benchmark (2026-12-10) and Phase 2 rebench | `backend/ai/benchmark_summary.json`, `backend/benchmarks/phase1/results.json`, `backend/benchmarks/phase2/rebench/calls.json` |
| NVIDIA documentation | build.nvidia.com model pages for Bolt E4B, Embed 8B and Rerank 8B; NeMo Retriever reranking and embedding NIM API references (request `query.text` / `passages[].text` / `truncate`, response `rankings[{index, logit}]`; embedding `dimensions`; dynamic embeddings for Embed 8B) |
| CI PostgreSQL 16 + pgvector | `backend/tests/test_pg_embedding_isolation.py`: dimension refusal, identity enforcement, ANN index limits, exact-search cost, in a transaction that is rolled back |

Production logs and the production database were **not** read. The sandbox has no route to the production API,
and no Render or database credentials were used.

## 1. Bolt E4B (`nvidia/nemotron-3.5-bolt-e4b`): root cause

**The provider's hosted deployment is degraded.** All three live requests got HTTP 400 with:

```
{"status":400,"title":"Bad Request","detail":"Function id '9fd8dea3-511e-4771-bafb-e6f207d11cc8': DEGRADED function cannot be invoked"}
```

The three requests were:
1. the exact Ping/monitor request (`max_tokens` 24, `temperature` 0, `chat_template_kwargs.enable_thinking=false`);
2. a normal vocabulary-generation request exactly as an admin job builds it (system + user prompt, `max_tokens`
   1,900, `temperature` 0.7);
3. the same minimal request **without** `chat_template_kwargs`.

Each answered in under 120 ms with the same function-state message. This is NVIDIA Cloud Functions reporting that
the function behind the model is in the DEGRADED state. The request never reached the model.

Ruled out, with evidence:

| Hypothesis | Verdict |
|---|---|
| Invalid payload / unsupported parameter | No. The minimal request and the one without `chat_template_kwargs` got the same answer. The payload holds only `model`, `messages`, `max_tokens`, `temperature`, `stream:false` and `chat_template_kwargs` (no `response_format`, tools, `top_p` or `max_completion_tokens`). That shape returned HTTP 200 on 64 of 64 calls in Phase 1 and 43 of 43 through the same adapter in the Phase 2 rebench. |
| Wrong endpoint or model ID | No. `POST https://integrate.api.nvidia.com/v1/chat/completions` with `nvidia/nemotron-3.5-bolt-e4b` (the build.nvidia.com ID); the provider resolved it to a function ID. |
| Authentication / permission | No. That would be 401/403; the same key served the rerank and embedding calls in the same run. |
| Request size / output limit | No. 24 output tokens fail the same way. |
| Structured output | Not involved. Bolt declares no JSON mode, so no `response_format` is ever sent. |
| Vocabist output validation | Not reached. |
| Rate limiting | No. That would be 429. |

**The Vocabist defect it exposed (fixed).** `_raise_for_status` mapped every 400 to `BadRequest`. `BadRequest` is
not fallbackable, so `run_chat` stopped the whole chain at Bolt ("another model would fail the same way"). It also
does not count toward the circuit breaker, so every request tried Bolt first. Bolt is the **primary** model for
`vocabulary_enrichment` (word lookups) and `classification`. While Bolt is degraded, those tasks failed outright
instead of falling back to Super VL / Lightning.

**Fix** (`backend/ai/errors.py`, `ai/providers/nvidia.py`, `ai/monitor.py`, `ai/budget.py`, `ai/diagnostics.py`,
`frontend/src/utils/aiAdmin.ts`):
* **New error.** A 400 whose body says the function cannot be invoked (`DEGRADED`/`INACTIVE`/`DEPLOYING`/`ERROR`
  function, "function cannot be invoked", "function is not active/ready/deployed") raises **`ModelDegraded`**
  (code `model_degraded`). It subclasses `ModelUnavailable`, so it is fallbackable, counts toward the circuit
  breaker and is not retried on the same model.
* **Budget:** the reservation is **released**. Nothing was processed.
* **Monitor:** category `provider_degraded`. It is not definitive (DEGRADED, then UNAVAILABLE after 3 failures) and
  backs off up to 1 hour instead of 5 minutes.
* **Diagnostics:** UNAVAILABLE with the reason "provider outage, not a problem with Vocabist's request". The app
  stops saying "refused as invalid".
* **Unchanged:** every other 400 is still a `BadRequest` that stops the chain. The global request builder is not
  changed.

**Acceptance criteria.** A valid response, output validation and usage extraction **cannot be verified while NVIDIA
reports the function degraded**. Bolt therefore stays as configured (the routing is not changed). After the fix
is deployed, the gateway falls back and the breaker opens, so traffic goes around Bolt without a routing change.
Re-run the probe (`backend/benchmarks/compat/RUN` on the audit branch, at most 3 Bolt calls) once NVIDIA lists the
model as available.

## 2. Rerank 1B / 8B: root cause of the 404

**Wrong endpoint in the deployed Ping, not a missing model.** Production runs `e8c3c14`, whose admin Ping (and
the stored runtime status) sent rerank models a **chat completion** (`gateway.ping` had no rerank branch). The chat
endpoint does not serve rerank models and answers 404. PR #7 fixed this on `main`: Ping and the monitor share
`monitor.probe_request`, which sends rerank models to the reranking endpoint. That fix is **not deployed**.

Live verification (2026-12-13), one query and three passages per model:

| Model | URL | HTTP | Result |
|---|---|---|---|
| `nvidia/nemotron-3.5-rerank-1b` | `https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-1b/reranking` | 200, 246 ms | indices {0,1,2}, sorted by logit, expected passage first |
| `nvidia/nemotron-3.5-rerank-8b` | `https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking` | 200, 1,357 ms | indices {0,1,2}, sorted by logit, expected passage first |

* **Request:** `{"model", "query": {"text"}, "passages": [{"text"}], "truncate": "END"}`. **Response:**
  `{"rankings": [{"index", "logit"}]}`. The index is the position in the request; a higher logit means more
  relevant. This matches the NeMo Retriever reranking reference.
* **Self-hosted NIM:** it uses `/v1/ranking` instead. The hosted API uses the path above. The underscore form
  (`nemotron-3_5-rerank-…`) answered 404 in Phase 1.
* **Code:** no change was needed beyond PR #7. Regression tests cover the URL, payload, ordering, 404 →
  `endpoint_missing`, and that Ping and the monitor never use chat.
* **Where reranking is used:** nothing in the product calls reranking (`gateway.run_rerank` has no caller), and no
  task routes to it.

## 3. Embed 8B (`nvidia/nemotron-3.5-embed-8b`): compatibility

**Verified dimensions (live):**
* Embed 1B: **2048**.
* Embed 8B: **4096**.
* Embed 8B with `"dimensions": 2048`: **2048** (dynamic embeddings are supported).

**Production store** (migration 009):
* `public.word_embeddings.embedding vector(2048)`, identity columns `embedding_model` / `embedding_version`,
  `UNIQUE (word_id, embedding_model, embedding_version)`.
* Search is `match_word_embeddings(vector(2048), p_model, p_version, …)`: an **exact** cosine scan filtered by
  identity, with no ANN index.
* The production identity is `nvidia/nemotron-3.5-embed-1b` / `v2` (`registry.ACTIVE_EMBEDDING_KEY =
  nemotron-embed-v2`).

**Isolated retrieval comparison** (identical 60 queries and judgements; 271 curated library definitions; not
production data):

| Configuration | Dims | Recall@1 | Recall@5 | Recall@10 | MRR | NDCG@10 | Batch of 32, median | Storage per vector |
|---|---|---|---|---|---|---|---|---|
| Embed 1B (production) | 2048 | 0.667 | 0.983 | 0.983 | 0.807 | 0.851 | 650 ms docs / 408 ms queries | 8,200 B (78 MB per 10k words) |
| Embed 8B | 4096 | 0.767 | 0.983 | 1.000 | 0.860 | 0.895 | 1,207 / 815 ms | 16,392 B (156 MB per 10k) |
| Embed 8B @ 2048 | 2048 | 0.767 | 0.983 | 1.000 | 0.857 | 0.892 | 511 / 409 ms | 8,200 B (78 MB per 10k) |

The 1B and 8B figures reproduce Phase 1 exactly (MRR 0.807 / 0.860).

**PostgreSQL facts** (CI, **pgvector 1.0.0** on PostgreSQL 16; `test_pg_embedding_isolation.py`; exact cosine top-10 over 1,000 vectors: 4.8 ms at 2048 dimensions and 7.7 ms at 4096 on the CI runner, not production; 8,196 vs 16,388 bytes per stored vector):
* A `vector(2048)` column refuses a 4096 vector, and a `vector(4096)` column refuses a 2048 vector. Nothing is
  truncated or padded.
* HNSW: `vector` allows at most 2,000 dimensions, `halfvec` at most 4,000. The production 2048 column cannot have an
  HNSW index on `vector`, but could on a `halfvec(2048)` copy. A 4096 column cannot be ANN-indexed at all.
* A function parameter's `vector(4096)` typmod is **not enforced** by PostgreSQL. The design function checks
  `vector_dims` explicitly.

**Status:**
* Embed 8B stays **blocked**: `routing_blockers`, the toggle answers 409, `validate_chain` refuses it, and
  `resolve_chain` drops it.
* Embed 1B stays the production identity.
* Mixing is impossible three ways: the column type, the identity filter in the search function, and the gateway's
  dimension check, which refuses any vector whose length is not the model's declared size.

### Future migration (designed and tested in isolation, not applied)

* **Option A: a separate 4096 table** (`docs/ai/design/embedding_v3_isolated_store.sql`). The table has
  `vector(4096)`, CHECK constraints on identity (`nvidia/nemotron-3.5-embed-8b` / `v3`) and a search function that
  refuses any other identity or dimension, with RLS on and `service_role` only.
  * Cost: 2× storage, about 2× embedding latency, exact scan only (no ANN index possible).
  * Gain: best quality (MRR 0.860).
* **Option B (recommended): Embed 8B @ 2048 as a new identity in a separate table or the same table.**
  * Gain: same storage and latency as today, MRR 0.857 (about +0.05 over Embed 1B), and still indexable with a
    `halfvec(2048)` HNSW index later.
  * Separation: the vectors are a **different space** from Embed 1B. They need their own identity (e.g.
    `nvidia/nemotron-3.5-embed-8b` / `v3-2048`) and must never be compared with v2 rows. The existing identity
    filter already guarantees that.
  * Code needed:
    * a registry entry with `request_params {"dimensions": 2048}` and `embedding_dims 2048`;
    * `provider.embed` passing `dimensions` (it sends no extra parameters today);
    * an `EMBEDDING_IDENTITIES` entry.
* **Cutover for either option:**
  1. Add the identity (blocked).
  2. Backfill every word beside the v2 rows. At the measured 0.5–1.2 s per 32 texts that is about 3–7 minutes per
     10k words, within the free-tier request rate.
  3. Verify the counts and run the retrieval comparison on production words, read-only.
  4. Switch `ACTIVE_EMBEDDING_KEY` and the `semantic_embedding` route in **one** release.
  5. Keep the v2 rows until the new space has been verified for a full cycle.

  **Rollback** is switching the key back: the v2 rows are untouched.

## 4. Compatibility matrix (active models)

Columns: endpoint answers / authentication / request accepted / valid response / passes output validation /
production workflow.

| Model | Capability | Evidence date | Endpoint | Auth | Request | Valid response | Validation | Production workflow |
|---|---|---|---|---|---|---|---|---|
| Bolt E4B | chat, JSON by prompt, translation | 2026-12-13 live | yes | yes | **refused: provider function DEGRADED** | — | — | enrichment and classification primary; fallback in 6 chains |
| Super VL | chat, vision | Phase 1/2 (2026-12-10/11) | yes | yes | yes | yes | yes | primary in 9 chains |
| Lightning | chat | Phase 1/2 | yes | yes | yes | yes | yes | fallback |
| Inkling 2 Mini | chat, JSON mode | Phase 1 closure | yes | yes | yes | yes (6,000-token floor) | yes | generation fallback |
| Ultra, Nano Omni | chat (experimental) | Phase 2 | yes | yes | yes | yes | not in a route | none |
| Embed 1B (v2) | embedding 2048 | 2026-12-13 live | yes | yes | yes | 2048 dims | dims check | `semantic_embedding` (only model) |
| Embed 8B | embedding 4096 | 2026-12-13 live | yes | yes | yes | 4096 (2048 on request) | refused by store | **blocked** |
| Rerank 1B / 8B | rerank | 2026-12-13 live | yes | yes | yes | ordered rankings | — | none (no caller) |
| Riva Translate | translation | Phase 1 | yes | yes | yes | yes | language check | translation primary |
| Magpie TTS | speech (gRPC) | Phase 1 | yes | yes | yes | yes | WAV check | speech |
| Content Safety | moderation (experimental) | Phase 1 | yes | yes | yes | — | — | none |
| Retired (Kimi K3, gpt-oss-20b, Embed 3 1B, Nemotron 3 Super, Muse Glimmer) | — | HTTP 410 | no | — | — | — | — | refused everywhere |

"Phase 1/2" rows were not re-verified live in this audit.

## 5. Routing audit and recommendation (not applied)

Defaults (`ai/router.py`): Bolt appears as primary for `vocabulary_enrichment` and `classification`, and as a
fallback in `vocabulary_generation`, `advanced_vocabulary_analysis`, `practice_generation`, `translation`,
`advanced_agentic_task`, `ai_coach` and `content_review`. No retired or blocked model is in any default chain.
Saved production overrides were **not readable** from here; the admin Task Routing screen flags any saved chain
with a retired model, and such models are skipped at run time.

Enforcement verified by tests:
* retired models: 409 on enable, 400 on routing, skipped by `resolve_chain`;
* blocked embedding models: refused by validation and dropped from the chain;
* capability mismatch: 400;
* an empty or unusable chain fails clearly, with no silent switch;
* every failed fallback attempt has its own reservation and usage event.

Gap: saving routing does not check the *current* provider health, which changes by the minute. A degraded model
can be saved; it is skipped by the circuit breaker at run time.

Recommended while NVIDIA reports Bolt degraded (owner decision; restore Bolt when the probe passes):

| Task | Today | Recommended |
|---|---|---|
| vocabulary_enrichment | Bolt → Super VL → Lightning | Super VL → Lightning (→ Bolt last) |
| classification | Bolt → Lightning | Lightning → Super VL |
| others containing Bolt | Bolt as a fallback | unchanged (the fix makes the fallback skip a degraded Bolt) |
| semantic_embedding | Embed 1B | unchanged |

## 6. Budgets and Auto-Pinger

The durable ledger (H-1, migration 029) was re-checked by the existing PostgreSQL suite:
* atomic reservation under a row lock (50 concurrent reservations never exceed the limit);
* one reservation per provider attempt, including retries and fallbacks;
* timeouts charged in full; refusals before inference (now including `model_degraded`) released;
* late settlement once, on the original UTC day; expiry by the recovery loop on every instance without double
  charging;
* idempotent IDs (a reuse with other parameters is refused); compare-and-swap on settings.

The dashboard's 19,193 tokens over 7 requests is about 2,700 tokens per request.

Conservative daily limits (owner decision; **not applied**):

| Task | Limit (tokens/day) |
|---|---|
| vocabulary_generation | 400,000 |
| vocabulary_enrichment | 200,000 |
| ai_coach, ai_coach_advanced | 200,000 each |
| practice_generation | 150,000 |
| translation | 100,000 |
| content_review | 150,000 |
| others | 50,000 each |
| model_health_check | 300,000 (default; environment) |

The Auto-Pinger stays **off** (default; nothing was enabled).

## 7. Regression tests added

* `backend/tests/test_ai_model_compat.py`:
  * Bolt: the minimal and vocabulary request shapes; no `response_format`; usage extraction; the degraded-function
    400 → `ModelDegraded` (fallback, breaker, budget release, monitor backoff, diagnostics); a genuine 400 still
    stops the chain; 429/5xx fall back; output validation → DEGRADED, not an outage; repeated degraded answers
    open the breaker.
  * Rerank: URL, payload, logit ordering, 404 → `endpoint_missing`, no chat.
  * Embeddings: 4096/2000 refused for the 2048 space, 2048 accepted; Embed 8B blocked; Embed 1B identity preserved.
* `backend/tests/test_ai_model_compat_probe.py`: the probe tool against a fake NVIDIA, including the hard cap.
* `backend/tests/test_pg_embedding_isolation.py`: the PostgreSQL facts above.
* `frontend/tests/ai-admin-helpers.test.mjs`: `model_degraded`, and the old backend's raw text, read as a provider
  outage.

## 7a. Test evidence (head `a1faeb3`)

| Check | Run | Result |
|---|---|---|
| Backend unit | [49132561083](https://github.com/vocabl/Vocabist/actions/runs/49132561083) `test` | 1571 passed |
| PostgreSQL (incl. embedding isolation) + migration 029 rehearsal | same, `postgres` | 225 + 2 passed; APPLIED, then ALREADY_APPLIED |
| Real PostgREST e2e | same, `e2e-api` | 108, 3, 17, 24 passed, 0 failed |
| Docker, PowerShell | same | passed |
| Frontend (tests, tsc, eslint) | [49132563981](https://github.com/vocabl/Vocabist/actions/runs/49132563981) | 405 passed |
| Admin web | [49132567157](https://github.com/vocabl/Vocabist/actions/runs/49132567157) | 25 + 35 passed |
| Dependency audit / secret scan | [49132570180](https://github.com/vocabl/Vocabist/actions/runs/49132570180) / push run on `a1faeb3` | passed |
| Live probe (mocked gate + bounded live) | [49132043792](https://github.com/vocabl/Vocabist/actions/runs/49132043792) | 41 calls, 13,108 tokens |

## 8. Remaining limitations

* **Bolt:** cannot be verified working while NVIDIA reports its function degraded.
* **Deployment:** production still runs `e8c3c14`. The rerank Ping fix (PR #7) and this fix are not deployed.
* **Old error records:** they show "bad request to NVIDIA" (the old backend did not keep the provider's body).
  After deployment, new failures carry `model_degraded`.
* **Not read:** production logs and saved routing overrides.
* **Not re-verified live:** models other than Bolt, rerank and embeddings.

## 9. Owner actions

1. Review and merge `audit/ai-model-compat` with `[skip render]`.
2. Deploy the backend through the release procedure. That fixes the rerank Ping and the Bolt chain stop.
3. Optionally apply the routing recommendation in section 5 while Bolt is degraded.
4. Optionally set the daily budgets in section 6.
5. Re-run the probe when NVIDIA lists Bolt as available. Edit `backend/benchmarks/compat/RUN` on the audit branch;
   that makes at most 3 Bolt calls.
6. Embed 8B: decide between Option A and B. Building it needs a migration, a backfill and one cutover release
   (section 3).
