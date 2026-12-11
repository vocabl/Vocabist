# Embedding architecture and migration strategy

Decision for Phase 2: **production embedding behaviour is unchanged** (Embed 1B, identity `nvidia/nemotron-3.5-embed-1b` / `v2`,
2048 dimensions, no vector index). No migration was written, applied or proposed. This document records what Phase 1 measured,
what is safe to do later, and how, so a future decision does not have to rediscover it.

## Facts (Phase 1, run 48598650133)

| | Embed 1B (active) | Embed 8B |
|---|---|---|
| dimensions returned | 2048 | **4096** |
| retrieval, 60 queries over 271 definitions: recall@1 / recall@5 / MRR | 0.667 / 0.983 / 0.807 | 0.767 / 0.983 / 0.860 |
| median call | 274 ms | 333 ms (p95 1,118 ms) |
| rerank on top (8B reranker) | recall@1 0.900, MRR 0.944, about 4 s per query | not run |

Storage today: `word_embeddings.embedding vector(2048)`, unique on `(word_id, embedding_model, embedding_version)`; the search function
`match_word_embeddings(vector(2048), ...)` filters by model and version, so spaces never mix inside a query. There is **no vector
index** (exact scan), which is right for the current size.

pgvector limits that matter: an HNSW or IVFFlat index on `vector` accepts at most 2,000 dimensions; on `halfvec` at most 4,000. So a
4096-dimension vector can be stored (up to 16,000) but **not indexed** by either type.

## What is enforced now

* The gateway rejects an embedding whose length is not the model's registered `embedding_dims`: it is never truncated, padded or stored
  (`MalformedOutput`, tested). `semantic_search.valid_vector` repeats the check at storage.
* An embedding route takes exactly one model that has a stored identity; Embed 8B has `routing_blockers`, so it cannot be enabled or put
  in a chain (admin API: 409 / 400, tested).
* Embedding requests never fall back to another model.

## Options if Embed 8B is wanted later

| Option | Schema change | Index possible | Notes |
|---|---|---|---|
| A. Ask the provider for 2048 dimensions (`dimensions` request field, documented for the family; **not tested**) | none | yes (up to 2000 with `vector`; 2048 needs `halfvec`) | new identity `(embed-8b, v1, 2048)`; must be re-measured at 2048 with the same 60-query set before any decision |
| B. New 4096-d table and RPC | additive migration | no | exact scan; 16 KB per row; fine for thousands of words; migration with rollback, tested on PostgreSQL |
| C. `halfvec(2048)` for the existing column | alters storage | yes | halves storage; does not fix a width mismatch; only worth it if an index becomes necessary |
| D. Stay on Embed 1B | none | n/a | **recommended until retrieval quality is shown to limit the product** |

## Is an index needed?

Not yet, and none is created. Measure first: run `EXPLAIN ANALYZE SELECT * FROM public.match_word_embeddings(...)` with production
row counts and compare p95 against the search latency target. Exact scan over N rows of 2048 floats is roughly N x 8 KB read; an
index becomes worth its build time, memory and recall loss when the published row count reaches tens of thousands or p95 search
latency exceeds the target.

## Staged plan (option A, the least invasive; nothing here has been run)

0. **Decide**: is retrieval quality a product problem? (Phase 1: +0.10 recall@1 on 60 queries from a curated library: suggestive, not proof.)
1. **Experiment, no production data**: add a `dimensions` parameter to the embeddings call behind a flag; run the benchmark's retrieval set
   at 2048 dimensions. Acceptance: recall@1 and MRR at least equal to Embed 1B, p95 latency within the interactive budget, vectors exactly 2048.
2. **Register the identity** (`EMBEDDING_IDENTITIES`) inactive; keep `ACTIVE_EMBEDDING_KEY` on v2.
3. **Re-embed beside**, never over: an embedding job writes `(embed-8b, v1)` rows next to the v2 rows (the unique key allows both). Resumable,
   rate-limited, budget-capped (`AI_TOKEN_BUDGET_SEMANTIC_EMBEDDING`).
4. **Recalibrate** the per-identity thresholds (`ai/calibration.py`, `ai/dedup.py` profiles); they are not transferable between spaces.
5. **Shadow compare**: run both searches for a period, log overlap and disagreements; no user impact.
6. **Switch** `ACTIVE_EMBEDDING_KEY` and the default route in one reviewed change (a deploy).
7. **Keep v2 rows** for a rollback window (at least 30 days), then optionally delete them in a separate, explicit step.

**Rollback** at any stage before 7: set `ACTIVE_EMBEDDING_KEY` back (the v2 vectors were never touched); delete the new identity's rows with
`DELETE FROM word_embeddings WHERE embedding_model = 'nvidia/nemotron-3.5-embed-8b' AND embedding_version = 'v1'`; no schema change exists to undo.
For option B the rollback is a down migration (drop the new table and function) that must be tested against real PostgreSQL in CI like the
existing `test_pg_*` suites, with RLS and grants matching migration 019, and applied only with explicit authorisation.

Migrations 027 (durable generation jobs) and 028 (word-key repair backups) remain proposed and unapplied; Phase 2 adds no migration.
