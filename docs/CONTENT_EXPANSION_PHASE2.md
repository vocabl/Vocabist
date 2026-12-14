# Phase 2 content expansion: architecture, process and status

Phase 2 expands the English-learning library beyond the 249 first-edition records (100 situations,
149 confused-word sets) that production holds as pending-review drafts (import run 49227503197).
Every new record is an AI-generated draft. It stays `REVIEW` with provenance `AI_GENERATED` until a
person publishes it. Nothing in this work publishes, approves or writes to production.

Current counts are in [§10](#10-current-dataset) and `backend/content_library/v2/manifest.json`.

## 1. Where each category lives

The audit found an existing table for five of the seven categories. Nothing new was created for them.

| Category | Stored as | Table | Import path today |
|---|---|---|---|
| Real-world scenarios | situation | `public.scenarios` | gated workflow `prod-content-write.yml` (ready) |
| Confused words | comparison set | `public.word_comparisons` | gated workflow `prod-content-write.yml` (ready) |
| Phrasal verbs | word entry, `entry_type = phrasal_verb`, `content_collection = phrasal_verbs` | `public.words` | gated workflow `prod-content-v2.yml`, kind `words` (built; needs migration 030, §8) |
| Idioms and expressions | word entry, `entry_type = idiom` or `expression`, `content_collection = idioms_expressions` | `public.words` | `prod-content-v2.yml`, kind `words` (§8) |
| Real-world English (functional language) | word entry, `entry_type = expression`, register labelled, `content_collection = real_world_english` | `public.words` | `prod-content-v2.yml`, kind `words` (§8) |
| Listen and Repeat | pronunciation drill, text only | `public.pronunciation_drills` (migration 030) | `prod-content-v2.yml`, kind `drills` (§9) |
| Listening exercises | transcript + comprehension questions, text only | `public.listening_exercises` (migration 030) | `prod-content-v2.yml`, kind `listening` (§9) |

Notes:

- Situations use the 25 stored categories. Migration 026 is live in production, because run
  49227503197 inserted all 60 situations in its new categories. The 20 requested situation areas
  map onto those categories, so no category migration is needed. For example, banking and
  customer service become `services`, and complaints become `problem_solving`. The finer
  subcategory is kept in the dataset metadata.
- A comparison's category is computed from its items' parts of speech, as in v1. The requested
  focus is metadata only. The focus areas are grammar, spelling or sound, British/American,
  formal/informal, academic or exam, context, and phrasal.
- Phrasal verbs keep all senses of one verb in a single row (`meanings[]`), because `words.canonical_key`
  is unique. Multiple senses are never stored as separate phrasal verbs.
- `words.domains` accepts a fixed list of 14 values, so the Real-world English and idiom
  subcategories are dataset metadata. The collection itself is the new nullable column
  `words.content_collection` (migration 030), used by `/api/expressions?collection=` and the
  admin filters.

## 2. Pipeline

| File | Purpose |
|---|---|
| `backend/content_pipeline/taxonomy.py` | 7 categories, 74 subcategories, 306 (category, subcategory, level) cells, targets and CEFR mix |
| `backend/content_pipeline/prompts.py` | versioned prompts (`PROMPT_VERSION`), each with one real v1 example |
| `backend/content_pipeline/records.py` | model output → stored row shape, and the validators |
| `backend/content_pipeline/dedup.py`, `normalize.py` | exact and near-duplicate detection |
| `backend/content_pipeline/runner.py` | resumable brainstorm → write → validate → pre-check → accept |
| `backend/content_pipeline/dataset.py` | append-only datasets in `backend/content_library/v2/*.jsonl` and `manifest.json` |
| `backend/tools/content_generate.py` | CLI: `plan`, `generate`, `report`, `merge`, `validate` |
| `.github/workflows/content-generation.yml` | manual generation in CI (the sandbox has no provider key) |
| `backend/content_batches/v2.py` | exposes v2 situations and comparisons to the library registry |

Flow per plan cell:

1. **Brainstorm.** One call returns about 10 distinct briefs (a title, a word set or a headword),
   with the existing items listed so the model avoids them. A brief is dropped before any record is
   written if it duplicates existing content, earlier briefs, or a near-identical title.
2. **Write.** One call writes complete records for 1 situation or listening exercise, 2
   comparisons, 2 word entries or 8 drills. The prompt holds the JSON shape and one real v1 record.
3. **Build and validate.** Each record is built deterministically in the stored shape, then
   validated (§4).
   - Building rotates answer positions with the v1 rule.
   - It keeps only vocabulary and key expressions that actually appear in the text.
4. **Deduplicate** against everything already accepted (§5).
5. **Pre-check.** A second model reviews the record (§4). `needs_correction` and `blocked` are
   rejected.
6. **Accept.** The record is appended to the run's `accepted/` file with metadata. Rejected
   records go to `rejected/` with their reasons.

The runner checkpoints after every model call (`state.json`, written atomically). It visits cells
round-robin, so even a partial run covers every subcategory and level, and a stopped run resumes.
A cell that yields nothing new three times in a row is marked saturated. It is not padded.

Merge: `python tools/content_generate.py merge --run DIR` validates and deduplicates the
candidates again before appending, refuses any `needs_correction` record, and rewrites the
manifest. Accepted lines are never edited or removed by the pipeline. Removing one is a reviewed
commit. `validate` re-checks the whole committed dataset in CI (`tests/test_content_pipeline_v2.py`).

## 3. Models, routing and cost

- **Generation** uses `Task.PRACTICE_GENERATION`, the existing route. Its default chain is
  `nemotron-super-vl` → `nemotron-bolt` → `nemotron-lightning`, and admins can change it.
- **Pre-check** uses `Task.CONTENT_REVIEW` (`ai/tasks/content_review.py`, the existing editorial
  pre-review). Its chain is super-vl → lightning → bolt.
- Fallback, retries, circuit breaker and token budgets all come from the existing gateway. Nothing
  is hard-coded to a provider.
- Observed in the calibration runs (14 Dec 2026):
  - Super VL answered most calls.
  - Bolt returned NVIDIA's "DEGRADED function" error on every call it got. The breaker passes over
    it, as designed in a1faeb3.
  - Lightning filled in when Super VL returned malformed JSON.
  - Every record stores the model that wrote it.
- **"Vocabist-1"** does not exist in this repository: there is no registry entry, route,
  benchmark or adaptation code (searched for `vocabist-1`, `adaptation`, `fine-tun`, `LoRA`). It
  was therefore not used and not benchmarked. To use it, it needs a hosted endpoint, a
  `ModelSpec`, a benchmark run (`ai-model-benchmark.yml`) and a route.
- **Cost:**
  - NVIDIA's hosted endpoints publish no per-token price (`ai/pricing.py` stays empty on purpose),
    so cost is reported as provider-reported tokens. The currency amount is "unavailable", not $0.
  - The calibration runs used about 1,000-4,300 tokens per accepted record, depending on the kind.
  - Each run is capped by calls, tokens and minutes per category, with a minimum interval between
    calls (about 4 calls a minute per category, under the documented 40 per minute per key).
- **No new paid infrastructure:** generation runs in GitHub Actions with the existing repository
  secret `NVIDIA_API_KEY`.

## 4. Quality controls

A record is accepted only if all of these pass:

| Check | Source |
|---|---|
| Publish gate as if reviewed | `scenarios.readiness`, `expressions.comparison_readiness`, `content_quality.publish_readiness` (incl. `expression_problems`) |
| Library quality rules (capitals, punctuation, repeated words, brackets, answer not printed in the prompt, examples use the word) | `library_quality.py` |
| Word schema and relations | `content_validation.validate_word` |
| English text only (loanword accents and IPA allowed, IPA flagged) | `records.common_problems` |
| No AI filler, no verification or source claims, no URLs or audio references | `records.common_problems` |
| **No etymology** ("originally", "comes from", "dates back" …) | `records.common_problems`: rejected, never accepted |
| Situations: 4+ dialogue lines, 4+ questions of 3+ types, 2+ vocabulary items and a key expression that appear in the text, a reply task using its target | `records.validate_scenario` |
| Comparisons: distinct headwords, a typical error, 2+ examples per item | `records.validate_comparison` |
| Word entries: register is formal / neutral / informal, examples use the expression, a context exercise exists | `records.validate_word` |
| Listening: every question carries an `evidence` quote that must appear verbatim in the transcript (answerable from the text); 4+ questions of 2+ types; length suits the level; speakers consistent | `records.validate_listening` |
| Drills: text at most 300 characters (the TTS limit), stress marking matches the text, minimal pairs are two single words, `audio = {"status": "not_generated"}` | `records.validate_drill` |
| Second model check (not drills) | the existing content pre-review; `needs_correction` / `blocked` rejected, `uncertain` flagged |

All 249 first-edition records pass these validators (`test_v1_library_passes_the_phase2_validators`),
so the bar is not lower than what was accepted before.

Flags mark things a person should check before publishing. They don't block import:

- `regional_usage_claim`: any British, American or other regional usage note.
- `ipa_needs_expert_check`.
- `pronunciation_detail_needs_expert_check`: every drill.
- `informal_register` and `informal_spoken_form`.
- `answer_form_check`: for example irregular forms such as "stole".
- `sensitive_topic:*`.
- `ai_precheck_uncertain` and `ai_precheck_unavailable`.

The admin library can filter by flag.

The pre-check helps but is not a substitute for review. In calibration it caught a scenario
question whose keyed answer was wrong and an exercise with two correct answers. Human review stays
mandatory.

## 5. Deduplication

Deterministic, so a re-run makes the same decisions:

| Kind | Exact key | Near duplicate |
|---|---|---|
| situation, listening | normalised title, id | stemmed topic words of the title (Jaccard ≥ 0.8); 3-gram overlap of context + dialogue (≥ 0.55) |
| comparison | sorted normalised headword set | summary 3-grams |
| word entry | `words.canonical_key` normalisation (quotes folded) | definition + example 3-grams |
| drill | focus + normalised text (+ pair) | — |

The comparison set is the v1 library, the older curated content (`scenario_content`,
`scenarios_p7`, `expression_content`, `WORD_BATCHES`, `word_bank.json`) and all accepted v2
records. The production dry run then re-checks situations and comparisons against the live rows
(same content, same title, same headword set) before anything is written. An embedding-based
semantic pass is possible through the existing `semantic_embedding` route. It is not enabled: the
deterministic checks caught the duplicates seen in calibration, and embeddings would add calls.

## 6. Admin review

In the mobile admin (Admin → Content library) and `GET /api/admin/library`:

- Filters for kind, status, category, CEFR level and search already existed. Two new filters were
  added: edition (first or second) and review flag. Pagination already existed.
- Each second-edition record shows the model, generation date, dataset version and its flags.
- **Bulk actions** (`POST /api/admin/library/bulk-status`, at most 100 records):
  - Reject requires a reason of at least 3 characters.
  - Publish requires "I reviewed every selected record".
  - Both require a typed count that must equal the selection.
  - Only rows still `REVIEW` change. Published rows are never touched. The publish gate runs on
    every row. Each change writes its own audit row.
- Individual review, edit, publish ("I reviewed this") and reject with a reason are unchanged.
- The in-app "Import" button now imports the first edition only. The second edition reaches
  production only through the gated workflow (`409` otherwise).
- The listing used to rebuild the filtered set once per item (quadratic). It is now linear, which
  matters at thousands of records.

## 7. Production import (situations and confused words)

The existing reviewed tools import the second edition unchanged. The writer's code
(`library_write.py`) is unchanged; only the tests' expected counts changed. v2 batches are
appended to the same registry (`content_batches.LIBRARIES`), so:

- the first edition is classified `skip_identical` (or `skip_existing` if an editor changed it)
  and is never overwritten;
- the second edition is classified `insert`, `duplicate` or `blocked` against the live rows;
- the writer inserts exactly the expected counts in one transaction, as `REVIEW` /
  `AI_GENERATED`, with one audit row each.

Order, all owner-operated:

1. Run "Production content import (manual, dry run only)" (`prod-content-import.yml`) on `main`.
   Note the insert counts for situations and comparisons, and confirm 0 blocked.
2. Run "Production content backup (manual, READ-ONLY, encrypted)", approve it, check
   `backup_created_and_verified`, keep the artifact offline, and note the run id
   (`docs/INDEPENDENT_CONTENT_BACKUP_RUNBOOK.md` §7). A new backup is required: the gate checks the
   library version and migration hashes, and v2 changes the library version.
3. Run "Production content import (manual, WRITES …)" with:
   - `confirm = insert-library-drafts`
   - `expected_project_sha256` = your fingerprint
   - `expected_scenarios` / `expected_comparisons` = the dry-run insert counts
   - `backup_verified = true`
   - `backup_run_id` = the backup run id
   - `backup_max_age_hours = 24`

   Approve `backup-gate`, then the import job.

Rollback: imported rows are pending review and invisible to learners. Reject them in the admin
(bulk reject with a reason), or use the targeted removal in `docs/CONTENT_IMPORT_RUNBOOK.md` §4,
which only removes rows still exactly as imported. A whole-database restore is never used for this.

## 8. Resolved (Track B): a gated import path for word entries

**Status, Track B:** built and tested, not run in production. What was built:

- backup format 2 now covers `words` and `topics` (with `pg_trgm` recreated in the production schema);
- one tool, `tools/content_v2_import.py`, with the workflow `prod-content-v2.yml` (kind `words`);
- migration 030 adds `words.content_collection`.

The owner's steps are in `docs/TRACK_B_OPERATIONS_RUNBOOK.md`. The original analysis follows.


Phrasal verbs, idioms, expressions and Real-world English are `words` rows. The only existing write
path for them is the in-app `POST /api/admin/vocabulary/import-batch`. It is insert-only and
REVIEW-only, but it has no backup gate. The rules for this work forbid production writes without a
verified backup, so these datasets are **not** registered in `WORD_BATCHES` and have no import
button.

Required change, to be reviewed before it is built:

1. **Backup coverage.** Add `public.words` and `public.topics` to `content_backup.TABLES`.
   - `words.topic` references `topics`.
   - The words indexes need `pg_trgm` (trigram) and English full-text search. The disposable
     restore must create the extension in the same schema as production, or the catalog comparison
     stops. That schema can only be confirmed against the Supabase project, which is why this was
     not built blind.
   - `topics` has `slug`, not `id`, as its key. The row digest must order by the primary key.
2. **A writer** `tools/words_write.py` mirroring `library_write.py`:
   - project fingerprint and TLS through `prod_migrate.Db`;
   - read-only phase with the write probe;
   - plan by `canonical_key` against the live table: insert or skip, never update;
   - rows built exactly as `content_ingest.ingest_word` builds them, minus `refresh_refs_for_new_key`,
     which updates other rows;
   - one transaction with a lock and a state re-check;
   - `INSERT … ON CONFLICT DO NOTHING` with the count equal to the plan;
   - audit rows and a read-only verification.
3. **Workflow** `prod-words-write.yml` with the same gates as `prod-content-write.yml`: protected
   environment, confirm phrase, fingerprint, expected counts per entry type, and the backup gate.

## 9. Resolved (Track B): Listen and Repeat and listening exercises

**Status, Track B:** built and tested, not run in production. What was built:

- migration 030 tables `listening_exercises` and `pronunciation_drills`;
- import kinds `listening` and `drills`;
- learner routes `/api/listening…` and `/api/drills…`;
- the app screens `app/listening` and `app/drills`;
- admin review `/api/admin/content/{kind}` and the app screen `/admin/content`;
- on-demand audio with long turns split into whole clips.

See `docs/SPEECH_AND_AUDIO_TRACK_B.md`. The original analysis follows.


Neither has a table, an endpoint or a screen today:

- Listen & Repeat reads word rows.
- Listening questions are built at runtime from words.
- Scenario dialogues have no audio.

The datasets are text-only and ready for a future table. Audio is never claimed: every record says
`"audio": {"status": "not_generated"}`, and `estimated_duration_s` is computed from the word count
at 140 words per minute.

**Audio status.**
- **Generated:** 0 audio assets. None was generated or verified.
- **When it is produced:** the existing TTS (`server.make_tts`, NVIDIA Magpie) generates audio on
  demand and caches it by text hash in `tts_cache`.
- **Limits:**
  - Text is capped at 300 characters per clip, which the drills respect.
  - The voices are American English only (Sofia; Ray is also verified), so "accent exposure" is
    not possible with the current speech system.
  - Listening transcripts longer than 300 characters would need chunked synthesis and a cost budget.

**Required change:**
1. A proposed migration adds `pronunciation_drills` and `listening_exercises`. Both follow the
   scenario lifecycle: status, provenance, `reviewed_by`, RLS with no policies, `service_role`
   grants, status functions with audit, and no audio URL columns.
2. Repository methods, admin review routes and learner routes are added. The learner routes hide
   the transcript until the learner answers.
3. A guarded TTS route (published id + turn index, never free text) is added, along with the screens.
4. The table-specific gated writer is added, following §8.

## 10. Current dataset

See `backend/content_library/v2/manifest.json` for the authoritative counts. The tables below are
filled in at the end of each generation round.

Generation stopped on 14 Dec 2026 at 17:05 UTC (11 CI rounds; later rounds were cancelled on request after their output was saved).

| Category | Accepted (committed) | Target | Rejected at generation | of which duplicates | Tokens (provider-reported, approx.) | Production table |
|---|---|---|---|---|---|---|
| Confused words | 278 | 1000 | 370 | 28 | 1,941,865 | word_comparisons |
| Idioms and expressions | 352 | 1000 | 468 | 4 | 1,867,893 | words (`prod-content-v2.yml`) |
| Listen and Repeat | 1032 | 2000 | 1608 | 1214 | 473,585 | pronunciation_drills (030) |
| Listening exercises | 385 | 1000 | 421 | 2 | 2,559,333 | listening_exercises (030) |
| Phrasal verbs | 195 | 1000 | 370 | 7 | 2,278,672 | words (`prod-content-v2.yml`) |
| Real-world English | 611 | 1500 | 1190 | 24 | 3,214,774 | words (`prod-content-v2.yml`) |
| Real-world scenarios | 569 | 1000 | 676 | 11 | 4,279,202 | scenarios |
| **Total** | **3422** | 8,500 | 5,103 | 1,290 | ~16.6 million | |

Model calls: 12,968 (3,293 failed after the whole fallback chain; most were rate limits or Bolt's DEGRADED errors). Cost in currency: unavailable (no published per-token price). Audio assets generated: 0.

Simulated production dry run (v1 stored as imported): situations insert 569 / skip_identical 100 / duplicate 0 / blocked 0; comparisons insert 278 / skip_identical 149 / duplicate 0 / blocked 0. The real dry run against production decides the expected counts.

Track B pruning (commit 5f8cbcc): the word identity now ignores punctuation, which removed 6
near-duplicates. The dataset now holds Real-world English 607 and Idioms and expressions 350.
Phrasal verbs (195), listening (385) and drills (1,032) are unchanged. QA of all 2,569 Track B
records: `docs/CONTENT_QA_TRACK_B.md`.
