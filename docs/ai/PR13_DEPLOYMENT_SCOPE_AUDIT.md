# PR #13 deployment scope audit: migration 030 and Track B

Done on 2026-12-15, before PR #13 is marked ready. This was read-only toward production: nothing was merged or deployed,
migration 030 was not applied in production, and no production setting or data was changed. All live checks ran on the
throwaway CI stack.

## Summary

* **Recommendation: Option A.** Deploy the merged code without migration 030 and keep Track B dormant. Apply 030 later
  as its own step, through the guarded `m030` stage.
* **Deploying without 030 is safe for every existing feature,** and nothing writes or loses data. Tested end to end in
  [run 49501048254](https://github.com/vocabl/Vocabist/actions/runs/49501048254).
* **Track B is dormant, not invisible.** Its list endpoints return empty lists. Its detail and admin write endpoints
  return HTTP 500 without 030, because the table is missing. No learner reaches them today (section 3).
* **PR #13 does not depend on 030.** A live 50-word job on this exact code without 030 completed with 0 Bolt calls and
  exact token reconciliation.
* **There is no blocker in the deployment scope.** The owner still has to mark the PR ready (this environment cannot) and
  accept the scope below.

## 1. What a merge deploys

Render auto-deploys `main` on a commit without `[skip render]` (`render.yaml`: `branch: main`,
`autoDeployTrigger: commit`). Production runs **`6e56fcd`** (deployment 8515632960). The merge deploys every commit since
then: 36 on `main` plus PR #13.

| Group | Commits | Production effect when deployed |
|---|---|---|
| PR #13: vocabulary generation (continuation, exclusions, Bolt quarantine, routing Inkling → Lightning → Super VL, cooldown off by default) | `b5f684a` … `ddc170d` | Intended. `PR13_FINAL_RELEASE_READINESS.md` |
| Track B API, admin and app: listening, drills, word collections | `1012525`, `a7a0d7d`, `dd678a7` | New endpoints, dormant without 030 (section 3) |
| Track B tooling: backup format 2, gated import, `m030` stage, PostgreSQL 17 CI | `374554e`, `a9d5c42`, `aed48e3`, `7cc9315`, `859a086` | None at runtime. Manual workflows on `main` behind the protected environment |
| Content pipeline and v2 drafts (JSONL, 8.2 MB) | `3a29d7f` … `5a0be68`, `5f8cbcc` | Admin library preview lists v2 drafts. In-app import of v2 batches answers 409. Startup memory about +15 MB (measured locally: 15 → 30 MB peak for `content_batches`) on the 512 MB plan |
| Other fixes | `0dd16bf` (expression gate no longer crashes on an empty headword), `0a1e68d` (admin review filters, typed-count bulk status), `748d036` (library version v2 for new imports) | Small. Admin and library only |
| Retrieval rerank prototype | `648526e` … `57eaf42` | Flag-gated (`AI_SEARCH_RERANK_EXPERIMENT` unset) and not wired into search |
| Documentation and benchmarks | the rest | None |

* **New environment switches.** Both are off by default: `CONTENT_AUDIO_TTS` and `VOCAB_GEN_RATE_LIMIT_COOLDOWN_S`.
* **What does not ship with the merge.** `apps/admin-web` is unchanged since `6e56fcd`. Mobile app changes ship only with a
  new app build.

## 2. Migration 030: objects and safety

`backend/migrations/proposed/030_content_collections_listening_drills.sql`:

| Object | Change | Effect on existing data |
|---|---|---|
| `words.content_collection` | nullable TEXT, CHECK `IS NULL OR IN (real_world_english, idioms_expressions, phrasal_verbs)` | NULL for every existing row; no row rewritten |
| `words_collection_status` | partial index `WHERE content_collection IS NOT NULL` | empty at creation |
| `listening_exercises`, `pronunciation_drills` | new tables with RLS on and no policies. REVOKE ALL, then GRANT SELECT, INSERT, UPDATE to `service_role` only | new tables only; no existing grant changes |
| `set_listening_status`, `set_drill_status` | status UPDATE plus `content_audit_log` INSERT in one function. EXECUTE granted to `service_role` only | none until called |
| `NOTIFY pgrst, 'reload schema'` | refreshes PostgREST | none |

* **Safety.**
  * The migration is additive and idempotent: it was applied twice in the scope run without errors.
  * Its guard refuses to run without 002, 018 and 023.
  * Production has 5,687 words and PostgreSQL 17.6 (ai-audit run 48999537394), so the `ALTER TABLE`, the CHECK and the
    index hold their locks only briefly.
* **The production stage `m030`** (`prod-db-migrations.yml`, runs on `main`, protected environment, `confirm=apply-030`)
  does the following:
  * checks the reviewed SHA-256 of the migration and its rollback, and the project fingerprint;
  * requires 001-024 all applied;
  * refuses a partly present 030;
  * applies it in one transaction (`psql -1`);
  * verifies every object, runs a functional check inside a rolled-back transaction, and confirms no row changed.
* **Rollback.** The rollback file refuses to run while the new tables hold rows or any word has a collection. Otherwise it
  drops the new objects and reloads PostgREST. It was rehearsed in phase 3 of the scope run: it applied cleanly, and
  everything afterwards behaved exactly as before 030.
* **Not rehearsed:** the old image `6e56fcd` running on a database with 030 applied. That combination only arises if 030
  is applied before the deploy and the image is then rolled back. In that case the old code's `select("*")` reads one
  extra NULL column. This is expected to be harmless but was not run.

## 3. Track B without 030: every code path

Status codes below are as observed in phase 1 of run 49501048254. That run used the merged code, the production schema
without 030 (001-024, 027, 029), and real HTTP through PostgREST.

| Endpoint (auth) | Without 030 | With 030, no content | Notes |
|---|---|---|---|
| `GET /api/listening`, `GET /api/drills` (learner) | **200, 0 items**, `available: true` | 200, 0 items | `_published_v2` catches the missing table and logs "listening unavailable". The `available` flag is misleading, though harmless while empty |
| `GET /api/listening/{id}`, `/transcript`, `/audio`; `GET /api/drills/{id}`, `/audio` (learner) | **500** | 404 | `_one_published_v2` does not catch the PostgREST error ("relation … does not exist") |
| `POST /api/listening/{id}/check` | 422 in the run (the test body failed validation); with a valid body the lookup runs first and returns 500 (from the code, not observed) | 422 | the event is written only after the lookup, so nothing is written |
| `POST /api/drills/{id}/practised` | **500** | 404 | no event written (lookup first) |
| `POST /api/speaking` with `kind=drill` | 404 in the run (speech assessment is not configured on the stack) | 404 | without 030 the drill lookup would be a 500 once speech is configured. Other kinds are unchanged |
| `GET /api/expressions[?collection=…]` (learner) | 200 | 200 | filter applied in Python. Without 030 a collection filter gives an empty list. Unfiltered output is unchanged plus `collection: null` |
| `GET /api/admin/vocabulary/review?collection=…` (admin) | 200 | 200 | Python filter, empty for a collection |
| `GET /api/admin/content/{listening,drills,words}` (admin) | 200: 385, 1,032 and 1,152 committed drafts, all `NOT_IMPORTED` | same | read from the committed JSONL; `storage: true` is misleading |
| `GET /api/admin/content/{kind}/{id}` | 200 | 200 | |
| `POST /api/admin/content/{listening,drills}/{id}/publish`, `/reject`, `/bulk-status` (admin) | **500** | 404, and `not_found` per row | the lookup fails before any RPC, so nothing is written |
| `POST /api/admin/content/words/{id}/publish` | 409 | 409 | words are reviewed in the existing Review Queue |

**No write can partially succeed without 030.** Every Track B write first reads the row from a table that does not exist.
* That read fails, so no RPC, event or audit row is ever reached.
* The scope run fingerprinted the curated words (id, headword, key, status, provenance, part of speech, level, definition),
  the published count and the audit log around every phase. All were unchanged, including after the failing publish,
  reject and bulk calls.
* With 030, bulk-status is one transaction per row by design, and reports per row.

**Silent empty results, by design.**
* The learner list endpoints and the admin "stored" lookup hide the missing table behind an empty result and a warning
  log line. The content is genuinely not in production (never imported), so the empty list is accurate. No data is
  dropped.
* The Track B import tool refuses to run without 030 (schema check), so content cannot be loaded into a half-ready schema.

**No background job, scheduler, startup or readiness path touches a 030 object.** `/readyz` checks the database
(`topics`) and the AI state, not Track B tables. `/healthz` and `/readyz` were 200 in all three phases.

**Who can reach the 500s.**
* Learners on today's app builds have no Track B screens.
* A future build lists the new screens, but the lists are empty, so no learner can open a detail page without crafting a
  URL.
* Admins can reach the admin publish and reject 500s only on the new app's content screen. There is nothing to publish
  until 030 and the import run.

Each 500 logs a traceback (`postgrest.exceptions.APIError`, "relation … does not exist").

## 4. Existing production features with the merged code, without 030

| Check | Phase 1 (no 030) | Phase 2 (030) | Phase 3 (rolled back) |
|---|---|---|---|
| `prod_smoke.py`, the learner smoke test of the production release process (throwaway account, deleted after) | 24 of 24 | 24 of 24 | 24 of 24 |
| `/healthz`, `/readyz` (database true), `/comparisons`, `/scenarios`, `/progress`, `/progress/overview`, `/expressions`, admin review queue, admin library, AI routing, AI jobs | all 200 | all 200 | all 200 |
| Curated words, published count, audit log | unchanged | unchanged | unchanged |
| API log tracebacks | 10 per check pass, all Track B "relation … does not exist" | **0** | 10, same cause |

## 5. PR #13 isolation

* **No 030 dependency in PR #13 code.**
  * `vocab_generation.py`, `ai/router.py`, `ai/gateway.py`, `ai/jobs.py`, `ai/tasks/vocabulary.py`, `content_ingest.py`
    and `generation_job_store.py` reference no 030 object.
  * Word reads use `select("*")` or fixed lists (`id,headword[,part_of_speech,cefr]`) without `content_collection`.
  * No word write sends that column.
* **Live 50-word job on the merged code without 030** (CI key, isolated stack, job `job_e9157025ca6c`):
  * routing `inkling-2-mini → nemotron-lightning → nemotron-super-vl`;
  * COMPLETED, `target_reached`, 50 of 50 accepted from 54 candidates, 2 rejected as existing bank words, 0 invalid;
  * 3 batches, 0 failed, 0 fallback;
  * Inkling 3 calls, Bolt 0 calls;
  * 13,694 tokens, equal to the usage events and the ledger, with 0 failed-call tokens;
  * every saved word REVIEW and `AI_GENERATED`; no duplicates, no overlap with the bank.

  It ran in 60 s. This is isolated-stack evidence with the CI key, not production.
* **Unrelated behaviour.** Section 1 lists every runtime change. None changes an existing endpoint's contract, except
  additive fields (`collection`, Track B fields) and the expression-gate crash fix.

## 6. Options

| | Option | Risk | Verdict |
|---|---|---|---|
| **A** | Deploy merged `main` without 030; Track B stays dormant | Track B detail and admin write endpoints answer 500 when called (no learner path today). Log noise if called. About +15 MB of memory | **Recommended.** Proven end to end in phases 1 and 3 |
| B | Apply 030 first through `m030`, then deploy | 030 is additive, idempotent and reversible while empty, and rehearsed here. It adds a production schema change to a release that does not need one. Old image plus 030 is not rehearsed | Safe, but not required for PR #13. Do it as its own step **after** the deploy is verified, as the start of the Track B runbook (`docs/TRACK_B_OPERATIONS_RUNBOOK.md`) |
| C | Split Track B out of the release | Track B is already on `main`, so this means reverting it on `main` (to be re-reverted later) or deploying a commit that is not `main`. Either departs from the release process (`main` is what Render deploys) and churns history | Not recommended |

## 7. Required checks and remaining blockers

* **CI on the head that will be merged:** backend (with both PostgreSQL jobs), frontend, admin-web and the secret scan.
  This adds the scope check, its results and this document; it is run again on that head.
* **Blockers in the deployment scope:** none.
* **Remaining before merge (owner):**
  1. mark PR #13 ready for review (not possible from this environment);
  2. accept that the merge deploys Track B code dormant, with 030 to follow separately.
* **Optional follow-ups (Track B, not this release):**
  * Map a missing table to 503 instead of 500 in `_one_published_v2` and the admin content routes.
  * Report `available: false` when the tables are missing.
  * Neither matters once 030 is applied.
