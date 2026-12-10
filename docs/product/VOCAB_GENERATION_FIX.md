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
| Each model call has one bounded same-model retry for 429/5xx/connection errors and no retry for timeouts. | Unchanged. The job adds its own bounded backoff between batches. |
| Default temperatures of 0.2–0.4 encourage repeats. | Generation calls use 0.7. |

No provider was added.

## Cost and performance

* The word index is read once per run, in 1,000-row pages, instead of once per batch.
  Each batch adds one `find_words_by_ids` query of at most 20 ids.
* The prompt carries at most 200 excluded headwords (about 400–600 tokens), never the
  whole bank.
* Prompt, completion and total tokens of successful responses are summed per job
  (`tokens`). Failed attempts are not included (the gateway gets no usage for them), so
  this under-reports when fallbacks happen.
* Token bounds for a 500-word job (standard enrichment; per call about 1.1k prompt tokens
  with a full exclusion list, `max_tokens` 3,500 for 20 words):
  * typical (mock run): 27 calls, about 90k tokens;
  * one model per batch at the full budget: 125 batches × 4.6k = about 575k;
  * worst case per run, where every batch first truncates on two models (a truncated answer is
    billed at the full `max_tokens`) and the 150-call limit is reached: about 2.1M tokens.
    Rich enrichment (5,900 per call) raises that to about 3.2M;
  * each of up to 5 resumes gets a new budget of 5 × the words still missing, so the
    theoretical ceiling for one job is about 6 × the per-run figure.
* On NVIDIA's hosted free tier there is no per-token billing; the binding limit is about
  40 requests per minute per key, shared with every other AI feature. A job makes one
  call at a time (30-60 s each), well under that.
* Batches from concurrent jobs are saved one at a time, so two jobs never both count
  the same word.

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

* `backend/vocab_generation.py`: engine, dedupe, exclusions, lifecycle helpers (new).
* `backend/ai/jobs.py`: wiring, cancel, resume, duplicate-job guard, recovery.
* `backend/ai/tasks/vocabulary.py`: output validation, token budget, temperature, usage.
* `backend/ai/prompts.py`: bounded exclusion text, letter focus.
* `backend/ai/gateway.py`: `NoModelAvailable.attempts`.
* `backend/ai/state_store.py`: `mutate_job` (atomic read-modify-write).
* `backend/content_ingest.py`: `context_from_words` (reuse one index per job).
* `backend/db/supabase_repo.py`, `base.py`, `mongo_repo.py`: paged word-index reads,
  `load_words_lexical_index`.
* `backend/admin_routes.py`: job views, 409s, `POST /ai/jobs/{id}/resume`.
* `frontend/app/admin/jobs.tsx`, `frontend/src/utils/generationJob.ts`,
  `frontend/src/api/admin.ts`: progress ("47 / 500 unique words generated"), remaining,
  batches, duplicate breakdown, model, fallback, reason, last error, timestamps, resume.
* Tests: `backend/tests/test_vocab_generation.py`,
  `backend/tests/test_admin_ai_platform_integration.py` (routes) and
  `frontend/tests/generation-jobs.test.mjs`.

## Known limits

* The job store is still JSON files on the API instance's disk, as before. A
  redeploy on an ephemeral disk loses job records; the words themselves are in the
  database. Claims and the persist lock are per process; the deployment runs one
  uvicorn process.
* Letter focus constrains initial letters for large banks. Reviewers may see batches
  clustered by letter.
* The inflection check covers regular forms only. Irregular forms (`children`, `went`),
  `-ves` plurals (`leaves`), `-ses`/`-sis` (`analyses`) and UK/US spellings are left to
  human review. Plurals with their own sense (`spectacles`, `quarters`, `minutes`) are
  discarded as duplicates when the singular exists.
* Pre-existing: `normalize_headword` drops non-ASCII letters and `ingest_word` stores
  that key as the headword, so `résumé` is saved as `rsum` and `naïve` collides with
  `nave`. Such words reach REVIEW only.
* The Supabase page loop assumes the server returns full 1,000-row pages (the default
  `max-rows`). A lower project setting truncates the index; insert-only writes keep
  that from overwriting anything, at the cost of wasted candidates.
