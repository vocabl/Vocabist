# AI vocabulary generation: target-driven jobs

Fix for admin generation jobs that stopped before the requested count and ended PARTIAL
with high duplicate rates:

| Job | Requested | Generated | New | Duplicates | Rejected | Result |
|-----|-----------|-----------|-----|------------|----------|--------|
| A1 · IELTS · noun | 500 | 201 | 47 | 154 | 0 | PARTIAL after 8 batches |
| C2 · CEFR · mixed | 100 | 124 | 14 | 110 | 0 | PARTIAL |
| A1 · GRE · mixed | 100 | 192 | 79 | 112 | 1 | PARTIAL |

## Root causes (old `backend/ai/jobs.py::_run_job`)

1. **Hard cap of about 200 candidates.** The loop ran at most `max_batches = 8` batches of
   at most 25 words, whatever the duplicate rate. Job 1 asked for 500 and stopped after
   8 batches with 201 candidates.
2. **The first provider error ended the job.** `except AIError: break`. One failed batch
   (every model in the route timed out or returned bad output) stopped the run. Job 2
   stopped after about 5 batches (124 candidates).
3. **Exclusions didn't help.** The prompt sent `avoid[:60]`: the first 60 headwords
   in database load order, unrelated to the job's level or part of speech. Words created
   by the job were appended to the end of that list and never reached the prompt. So the
   model returned the same common words batch after batch, and most counted as
   duplicates. The low default temperatures (0.2–0.4) made this worse.
4. **Overshoot.** The loop asked for `remaining + 3` words and saved every new one, so a
   job could save more words than requested.
5. **Empty answers counted as successful batches.** Any parseable JSON was a success, so
   `{"words": []}` used up a batch instead of triggering the fallback model.
6. **Duplicate checks could miss existing words.** `load_all_words_minimal()` ran an
   unpaged PostgREST query, and Supabase returns at most 1,000 rows. Above 1,000 words, an
   existing word could look new. `upsert_word` would then overwrite it, demoting a
   published word to REVIEW. Separately, `well being` and `well-being` have different
   normalized keys but the same canonical id, which also overwrote.
7. **No recovery.** A restart left jobs RUNNING forever. The background task was not
   referenced, so it could be garbage-collected mid-run. Jobs stored no stop reason.
8. **Cost.** `bulk_ingest` reloaded the whole word list, exam list and topic list on
   every batch.

## New algorithm (`backend/vocab_generation.py`, wired in `backend/ai/jobs.py`)

The target is the number of NEW, VALID, UNIQUE words saved. Duplicates and rejected
entries never count.

```
claim the job (atomic; a live claim is never stolen)
adopt words a crashed run saved but did not record (pending_ids)
load the word index once (id, headword, part of speech, level; paged)
loop:
  stop if cancelled / target met / time limit / batch limit / candidate budget spent
  remaining = requested - saved
  size = ceil(remaining / observed_yield), clamped to [5, 20]
  exclusions = this job's recent words + a rotating sample of bank words at the same
               level and part of speech (max 200 words / 3,000 characters)
  if the relevant bank slice is larger than the list can carry:
      ask for words starting with one rotating letter group, and exclude that slice
  call the model (route fallback inside the gateway)
    failure: back off (transient 2 s, 4 s, 8 s ...; rate limit 10 s, 20 s, 40 s ...),
             stop after 4 consecutive failures; configuration errors stop at once
  dedupe: in-job seen set -> bank index -> conservative inflection check
          -> one fresh lookup of the batch ids (catches words created meanwhile)
  save at most `remaining` words (no overshoot), record progress after the batch
  stop as saturated after 4 consecutive batches without a new word
      (with letter focus: when every letter group has been dry twice)
```

Limits are in `GenerationConfig` and can be set with these environment variables:
`VOCAB_GEN_MAX_BATCH`, `VOCAB_GEN_MIN_BATCH`, `VOCAB_GEN_CANDIDATE_FACTOR` (default 5×
the remaining count), `VOCAB_GEN_MAX_BATCHES` (150 per run), `VOCAB_GEN_MAX_RUNTIME_S`
(3,600), `VOCAB_GEN_MAX_FAILURES` (4), `VOCAB_GEN_MAX_ZERO_YIELD` (4) and
`VOCAB_GEN_EXCLUSION_CAP` (200). Every loop exit is bounded by at least one of these
limits.

### Duplicate handling

* Normalized headword key (`vocab_schema.normalize_headword`) against the bank and against
  every word proposed earlier in the same job, including within one batch.
* Canonical-id collisions (`well being` vs `well-being`) count as duplicates.
* Job writes are insert-only (`repo.insert_word_if_absent`, a plain INSERT on Supabase).
  A word another writer commits after the duplicate check is refused by the
  database (unique `id` or `canonical_key`) and counted as a duplicate, never
  overwritten. Other ingest callers keep their upsert behaviour.
* Inflections are checked conservatively. A candidate counts as a duplicate only if it is
  a regular noun plural or verb form (‑s, ‑es, ‑ies, ‑ed, ‑ing, doubled consonants) of a
  bank or job word with the same part of speech. So `building` (noun) and `build` (verb)
  are both kept. Lexicalized plurals are never matched (`glasses`, `news`, `clothes`,
  `series` and others).
* The breakdown is stored: `duplicate_breakdown = {existing, in_job, inflection}`.

### Statuses

| Status | Meaning |
|--------|---------|
| QUEUED | Created or resumed, not yet claimed by a worker. |
| RUNNING | A worker holds the claim and heart-beats on every write. |
| COMPLETED | `valid_count == requested_count`. Never set because the loop ended. |
| PARTIAL | Stopped with some new words saved; `stop_reason` and `stop_detail` explain why. |
| FAILED | Stopped with no new words saved; `stop_reason` and `error` are set. |
| CANCELLED | An admin cancelled it. Words already saved stay counted and in REVIEW. |

The stop reasons are `target_reached`, `cancelled`, `candidate_budget_exhausted`,
`batch_limit`, `time_limit`, `saturated`, `provider_unavailable`,
`provider_configuration`, `database_error`, `interrupted` and `internal_error`. A
COMPLETED or CANCELLED job is never changed by recovery or by a worker that lost its
claim.

### API (admin only, backwards compatible)

* Job payloads keep every old field and add `remaining`, `progress {done,total,percent,
  label}`, `batches`, `failed_batches`, `duplicate_breakdown`, `surplus_count`,
  `models_used`, `fallback_batches`, `tokens`, `stop_reason`, `stop_detail`,
  `last_error`, `resumable`, `resume_count` and `updated_at`. `percent` is capped at 99
  unless the job is COMPLETED.
* `POST /api/admin/ai/jobs/{id}/resume` continues a PARTIAL or FAILED job for its
  remaining words, with the same id and settings, at most 5 times per job. It returns
  409 when the job can't be resumed.
* Creating or resuming a job while another QUEUED/RUNNING job has the same level, topic,
  part of speech, exam and type returns 409 with that job's id.
* `GET /ai/jobs` and `GET /ai/jobs/{id}` mark orphaned QUEUED/RUNNING jobs (no live task,
  no heartbeat for 15 minutes) as `interrupted`, so they can be resumed.

Generated words still go through `content_ingest.ingest_word` with provenance
`AI_GENERATED`. That path always assigns REVIEW. Nothing in this change publishes.

## Model routing audit

The route for `vocabulary_generation` is `nemotron-lightning → nemotron-super-vl →
nemotron-bolt`, all NVIDIA. The model ids (`nvidia/nemotron-3.5-lightning-30b-a3b`,
`nvidia/nemotron-3.5-super-vl-120b-a12b`, `nvidia/nemotron-3.5-bolt-e4b`) match
`ai/MODEL_INVENTORY.md`, which records them as verified live on 2026-12-02. They could not be
re-verified here because the sandbox has no credentials. Timeouts are 90 s, 120 s
(default) and 60 s.

| Finding | Change |
|---------|--------|
| A JSON answer with no usable entries counted as success. | `vocabulary.generate` passes a validator; it raises `MalformedOutput`, so the next model is tried. |
| Truncated output (`finish_reason=length`) is raised as `MalformedOutput` and falls back. Large batches with a tight budget made this likely; job 1 ran on the fallback model. | Batches are capped at 20 and the budget is scaled by enrichment level: 90, 160 or 280 tokens per entry plus 300, capped at 8,000. |
| When the whole route failed, `NoModelAvailable` dropped the per-model reasons. | The gateway attaches `attempts`. The job uses them to tell rate limits (longer backoff) from configuration errors (stop at once) from transient failures (retry). |
| Each model call had one bounded same-model retry for 429/5xx and ignored `Retry-After`. | The NVIDIA provider reads `Retry-After` (seconds or HTTP date) on 429 and 503. The gateway waits inline only up to 5 s; a longer wait is raised to the job, which sleeps in 5 s slices (renewing its lease, checking for cancellation), capped at `VOCAB_GEN_MAX_RETRY_AFTER_S` (300). |
| After a 429 every other model on the same key was tried and refused too. | `AI_RATE_LIMIT_SCOPE` (`auto` default): after two 429s from one provider in one request its remaining models are skipped; `provider` skips after the first, `model` never skips. NVIDIA's hosted limits depend on the model, so one 429 does not prove the key is exhausted. |
| Default temperatures of 0.2–0.4 encourage repeats. | Generation calls use 0.7. |

No provider was added.

## Cost, tokens and budgets

* The word index is read once per run with keyset pagination (`id > last`, ordered by id,
  1,000 per request) that stops only on an empty page: correct whatever the server's
  max-rows, and rows inserted or deleted during the read cannot shift later pages. Each
  batch adds one `find_words_by_ids` query of at most 20 ids.
* The prompt carries at most 200 excluded headwords (about 400–600 tokens), never the bank.
* Every model call is accounted, failed ones included: the gateway returns `calls` (model,
  ok, reason, usage) for each attempt. A cut-off answer carries the provider's usage (it is
  billed in full); when a provider reports nothing the gateway estimates ~4 characters per
  token and flags it (`estimated`). A call refused before inference (429, auth, 400) counts 0;
  a timeout counts the estimated prompt. The job stores `tokens` {prompt, completion, total,
  failed_calls_total, estimated_total}, `model_calls` {model: calls, failures, tokens},
  `retry_count`, `retry_waits_s` and, with a price set, `estimated_cost`.
* Budgets (whole job, across resumes): `VOCAB_GEN_MAX_TOKENS` (default 2,000,000) and
  `VOCAB_GEN_MAX_COST` with `VOCAB_GEN_COST_PER_1K_TOKENS` (default 0 = no price, no cost
  limit); per job `token_budget` / `cost_budget` on create, raised on resume. Before each
  batch the job projects its cost (the larger of the configured estimate and the job's
  observed average per call) and stops with `token_budget_exhausted` /
  `cost_budget_exhausted` instead of exceeding it. A single batch can still exceed the
  projection when fallbacks multiply calls; the overshoot is bounded by one batch.
* Token bounds for a 500-word job (standard enrichment; ~1.1k prompt tokens with a full
  exclusion list, `max_tokens` 3,500 for 20 words): typical (mock) 27 calls, ~90k tokens;
  one model per batch at the full budget 125 × 4.6k ≈ 575k; worst case per run (two cut-off
  fallbacks per batch, 150-call limit) ≈ 2.1M, rich enrichment ≈ 3.2M. The default token
  budget stops a job at 2M.
* NVIDIA's hosted free tier has no per-token billing but is rate limited (about 40 requests
  per minute per key for most models, shared with every AI feature); it is not unlimited.
  A job makes one call at a time (30–60 s each).

## Durable jobs (proposed migration 027)

* `ai_generation_jobs` holds each job (status, counters, lease, version, full record as
  JSONB). The API writes only through `ai_job_*` SQL functions: create (idempotent per
  admin + `Idempotency-Key`; one QUEUED/RUNNING job per settings, enforced by a partial
  unique index) and a compare-and-swap update that applies only to the version the caller
  read and never changes a COMPLETED or CANCELLED status. CHECK constraints refuse
  `valid_count > requested_count` and a RUNNING job without a worker. RLS on, no client
  role privileges, service_role SELECT/INSERT/UPDATE (no DELETE) and EXECUTE only.
* Every engine write is a guarded edit inside that compare-and-swap: it applies only
  while the worker holds the claim and renews the lease (`VOCAB_GEN_LEASE_S`, 900 s,
  longer than one model call through the whole route). A job can be claimed only when
  QUEUED or when its lease expired, so two instances never run it together and a stale
  worker can never overwrite newer state.
* Recovery: each instance sweeps at startup and every `VOCAB_GEN_SWEEP_S` (60 s) and
  resumes QUEUED/RUNNING jobs whose lease expired; the claim decides atomically which
  instance wins. Words saved but not yet recorded when a process died are adopted
  (`pending_ids`), so nothing is lost or double-counted. After
  `VOCAB_GEN_MAX_AUTO_RECOVERIES` (3) takeovers a job is marked PARTIAL/FAILED
  `interrupted` for an admin. On a graceful shutdown (deploys) the instance releases its
  leases and another continues at once; a release is not counted as a crash.
* Store selection (`AI_JOB_STORE`): `auto` (default) uses the database once migration 027
  is applied and keeps the previous instance-local files until then (now with an OS file
  lock and versions). The list response reports `job_store` {kind, durable, note}; the
  admin screen warns when jobs are not durable. A database outage is an error (503), never
  a silent switch to files.
* Legacy job files: `POST /api/admin/ai/jobs/import-legacy` (dry run unless
  `{"dry_run": false}`) copies them in. Insert only (an existing id is skipped), active
  legacy jobs are imported as `interrupted` (never auto-run), files are never changed or
  deleted, unreadable files are reported.
* Rollback: `027_ai_generation_jobs_rollback.sql` drops the functions (the API falls back
  to files) and keeps every row in `ai_generation_jobs_rolled_back_027`; it refuses to
  overwrite an earlier rollback. Restore after re-applying 027 with one INSERT … SELECT.

## Unicode

* `normalize_headword` now keeps letters of every script with their accents, composed
  (NFC); curly apostrophes become `'`. For ASCII input it is byte-for-byte the old
  function (checked on 200,000 random strings and every headword in the repo), so no
  existing ASCII key changes. `résumé` and `resume` are different keys.
* `canonical_id` keeps the ASCII slug for ASCII keys; an accented key gets the folded slug
  plus 8 hex of a hash of the full key (`résumé` → `resume-uf8918de2`), so it never takes
  the id of the plain word.
* Generation counts an accent variant (`café` when `cafe` exists) as a duplicate only
  with the same part of speech; `résumé` (noun) beside `resume` (verb) is kept.
* Learner answer checking folds accents, so `cafe` and `café` are both accepted.
* Stored words damaged by the old key (`rsum`, `caf`): `tools/word_key_repair.py audit`
  (read-only) proposes evidence-based repairs (the row's own definition/examples contain
  the accented word) and lists conflicts and suspects; `apply` (confirmation phrase, one
  transaction, aborts if any row changed since the audit) backs up every old value in
  `word_key_repairs` (proposed migration 028); `rollback` restores a batch. Only
  `headword` and `canonical_key` change; ids, statuses and content never do. Nothing runs
  automatically and production use needs owner approval.

## Simulated comparison (mock model, not production evidence)

`tests/test_vocab_generation.py` uses a mock model that proposes common words first
and follows the exclusion and letter instructions 95% of the time. Running the old loop and
the new engine against the same mock, the old loop reproduces the reported pattern:

| Scenario | Old loop | New engine |
|----------|----------|-----------|
| Job 1 (500, bank has the 300 commonest) | FAILED: 8 batches, 200 candidates, 0 new | COMPLETED 500, 27 batches, 529 candidates, 28 duplicates |
| Job 2 (100, model errors in batches 6–7) | FAILED at the first error: 125 candidates, 0 new | COMPLETED 100, 106 candidates, 2 failed batches retried |
| Job 3 (100, 1 in 10 entries invalid) | PARTIAL: 8 batches, 200 candidates, 38 new | COMPLETED 100, 117 candidates, rejected entries not counted |

With a model that follows instructions only 50% of the time, the 500-word job still
completes, using 1,000 candidates. Real duplicate rates depend on the model and on how
many relevant words the bank already holds. Small levels such as A1 nouns can run out
of new words for real, and the job then ends PARTIAL with `saturated` instead of
claiming success.

## Files

* `backend/vocab_generation.py`: engine (leases, waits, budgets, accounting, cancellation).
* `backend/generation_job_store.py`: versioned job store (PostgreSQL / file / memory).
* `backend/migrations/proposed/027_*`, `028_*`: durable jobs, repair backups, rollbacks.
* `backend/ai/jobs.py`: store selection, create/cancel/resume, recovery, legacy import.
* `backend/ai/gateway.py`, `ai/errors.py`, `ai/providers/nvidia.py`: Retry-After,
  per-call usage, rate-limit skipping.
* `backend/vocab_schema.py`, `practice_engine.py`, `tools/word_key_repair.py`: Unicode.
* `backend/db/supabase_repo.py`: keyset pagination, `ai_job_*` RPCs, insert-only writes.
* `backend/admin_routes.py`, `server.py` (lifespan: recovery start, lease release).
* Frontend: `app/admin/jobs.tsx`, `src/utils/generationJob.ts`, `src/api/admin.ts`.
* Tests: `test_vocab_generation.py`, `test_generation_durability.py`,
  `test_pg_generation_jobs.py` (real PostgreSQL), `test_admin_ai_platform_integration.py`,
  `frontend/tests/generation-jobs.test.mjs`.

## Known limits

* Migrations 027 and 028 are proposed, not applied. Until 027 is applied, jobs stay
  instance-local files and are lost by a redeploy on Render (no persistent disk).
* Leases use the API instances' clocks (NTP-synchronised on Render); a clock skew larger
  than the 900 s lease could let an instance take over a live job early. Insert-only word
  writes still prevent any overwrite in that case.
* Letter focus constrains initial letters for large banks; reviewers may see batches
  clustered by letter.
* The inflection check covers regular forms only (not `children`, `went`, `leaves`,
  `analyses`, UK/US spellings); plurals with their own sense (`spectacles`) are discarded
  when the singular exists.
* Token estimates (when a provider reports no usage) are approximate (~4 characters per
  token) and flagged; budgets can be exceeded by at most one batch.
