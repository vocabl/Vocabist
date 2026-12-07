# NVIDIA content pre-review report (Phase 7.1)

## Summary

This report is up to date as of commit `4bc9f21`, the last non-docs commit of Phase 7.1. Nothing
in the pre-review changed after `ac9634f`, and no backend file changed after `dc946a1`.
Backend unit and API tests, the PostgreSQL job and the `e2e-api` job passed on `dc946a1`
(Backend tests run 47869735392). The emulator workflow, which repeats the API checks against
its own stack, passed on `4bc9f21` (run
[47890138308](https://github.com/vocabl/Vocabist/actions/runs/47890138308)). Every "NVIDIA configured" result in this
report comes from a mocked endpoint or a local stand-in (simulated provider), not from NVIDIA.
The results on the final commit are in `docs/PHASE_7_1_FINAL_RELEASE_HANDOVER.md`.

The NVIDIA editorial pre-review is built and tested. It runs through the existing AI Gateway
as the new task `content_review`. The route tries `nemotron-super-vl` first, then
`nemotron-lightning`, then `nemotron-bolt`.

**No real NVIDIA review of the content has been run yet.** There were three reasons:

- The GitHub repository has no `NVIDIA_API_KEY` secret. The workflow
  "NVIDIA content pre-review (repository batches)" ran on `ac9634f`, found the secret empty,
  and ran only the rules-only check.
- This development sandbox has no internet access, so it cannot reach NVIDIA either.
- The NVIDIA key you configured is on the Render backend. That backend is not deployed with
  Phase 7.1 and does not have migration 024, so the admin pre-review screen cannot run there
  yet.

All Phase 7.1 content stays in REVIEW. Nothing was published.

Everything below that mentions model answers was tested against a mocked NVIDIA endpoint
(unit tests) or a local stand-in (end-to-end tests). None of those answers came from NVIDIA,
and none of them say anything about the quality of the content.

## Content that was checked

| Source | Kind | Items |
|---|---|---|
| `content_batches/p7-words-a1-a2` | words | 101 (A1 51, A2 50) |
| `content_batches/p7-words-b1` | words | 75 |
| `content_batches/p7-words-b2` | words | 50 |
| `content_batches/p7-words-c1-c2` | words | 25 (C1 15, C2 10) |
| `content_batches/p7-expressions` | phrasal verbs 10, idioms 6, expressions 6 | 22 |
| `content_batches/articles_p7` | reading articles | 6 (one per level A1–C2) |
| `content_batches/scenarios_p7` | scenarios with reply tasks | 8 |
| `expression_content.EXPRESSIONS` (Phase 6) | phrasal verbs 12, idioms 5, expressions 3 | 20 |
| `expression_content.COMPARISONS` (Phase 6) | confused-word comparisons | 6 |
| `scenario_content.SCENARIOS` (Phase 5) | scenarios | 12 |
| **Total** | | **325** |

These counts match the Phase 7 expectation of 251 words, 22 expressions, 6 articles and
8 scenarios.

## Results available now: rules-only checks (no AI)

The rules-only checks cover duplicates and near-duplicates, self-referential and
contradictory relations, and the full publish gate. They ran on all 325 items with
`python backend/tools/nvidia_prereview.py --dry-run --include-phase6`.

- **First run:** 323 items were ready for human review. Two items needed correction:
  `clarify` (B2) and `explain` (A2) had almost the same definition ("to make something
  clear(er) or easy/easier to understand"), so the definitions did not tell the two words
  apart.
- **Fixed:** the `clarify` definition now reads "to make something that is confusing or
  uncertain clearer, usually by giving more details".
- **Now:** all 325 items pass the rules-only checks.

Rules-only results by group:

| Group | Count |
|---|---|
| Items ready for human review | 325 |
| Items needing correction | 0 |
| Items with uncertain facts | not assessed. Only the model check can report uncertainty, and it has not run |
| Items blocked by quality issues | 0 (every item is blocked only by `AI_NOT_REVIEWED`, which is expected) |
| Items that could not be processed | 325 for the AI review (no key available) |

**All 325 items still need human review.** Nothing was approved or published.

## How the pre-review works

### Checks

The pre-review asks for 15 checks. Each kind of content gets only the checks that apply to
it.

| Code | Check | Decided by | Asked for |
|---|---|---|---|
| `definition_accuracy` | Definition accuracy and clarity | model | words, comparisons |
| `cefr_suitability` | CEFR suitability | model | all |
| `example_naturalness` | Natural example sentences | model | words, comparisons |
| `grammar_pos` | Grammar and part of speech | model | words, comparisons |
| `example_shows_meaning` | Examples show the intended meaning | model | words, comparisons |
| `duplicates` | Duplicate or near-duplicate content | rules | all |
| `synonyms_antonyms` | Correct synonyms and antonyms | model | words (idioms only when they list any) |
| `circular_relations` | Self-referential or circular relations | rules | words |
| `regional_claims` | Regional spelling and vocabulary claims | model | all |
| `register_usage` | Register and usage labels | model | words, comparisons |
| `collocation_naturalness` | Natural collocations | model | words |
| `phrasal_grammar` | Phrasal verb separability and object | model | phrasal verbs |
| `idiom_meaning` | Idiom explanation gives the real meaning | model | idioms, expressions |
| `questions_answerable` | Questions answerable from the text | model | articles, comparisons, scenarios |
| `scenario_realism` | Realistic scenario, questions and reply tasks | model | scenarios |

### What the result contains

Each result has:

- the item id
- an overall outcome: `ready_for_human_review`, `needs_correction`, `uncertain` or `blocked`
- each check with its status, a note and its source (rules or model)
- the issues found, each with a severity
- suggested corrections, shown next to the original text
- the model's confidence
- the claims a person must verify
- a flag for when human verification matters most
- the publish gate's own blocking codes
- provider, model, prompt version, content hash and review time

### How the outcome is decided

- **`blocked`:** the publish gate finds a problem other than `AI_NOT_REVIEWED`.
- **`needs_correction`:** a check failed, or an issue has high severity.
- **`uncertain`:** a check is uncertain, the model listed claims to verify, or its
  confidence is below 0.6.
- **`ready_for_human_review`:** none of the above.

A check the model left out counts as uncertain, not as a pass. Human review is always
required, whatever the outcome.

### Safety rules

- **Only content is sent.** The provider receives the content fields and nothing about
  learners, administrators or progress. Tests check the prompt for this.
- **No invented facts.** The model is told not to invent IPA, pronunciation, etymology,
  citations or regional facts, and to answer "uncertain" when it cannot verify something.
- **Some suggestions are always dropped:** any suggestion for pronunciation, IPA, etymology,
  sources, status, provenance or review fields.
- **Results are stored apart from the content.** They go into `public.content_prereviews`
  (migration 024), one row per item, content hash and prompt version. Nothing in the content
  is overwritten.
- **Accepting is a separate, limited edit.** Only `simple_definition`, `example`,
  `easy_example`, `common_mistakes`, `usage_notes` and `literal_meaning` can be accepted, only
  on a word in review, and only against the current content hash. Accepting goes through the
  normal audited word edit, plus a `prereview_accept` audit row. The word stays in REVIEW.
- **Some things never change:** provenance stays AI_GENERATED, `human_reviewed` is never set,
  and nothing is published.
- **Resumable without repeat calls.** An unchanged item is skipped. An edited item gets a new
  hash and is reviewed again.
- **Failures store nothing.** A provider failure (rate limit, timeout, 5xx, invalid output)
  stores nothing, and the item is retried on the next run. A run stops after two
  consecutive failures.

### Workflow states

No new content status was added. The five stages map onto what already exists:

| Stage | How it is represented |
|---|---|
| AI_GENERATED | `provenance = 'AI_GENERATED'` |
| NVIDIA_PRE_REVIEWED | a `content_prereviews` row for the current content hash |
| HUMAN_REVIEW_REQUIRED | `status = 'REVIEW'` |
| HUMAN_APPROVED, then PUBLISHED | the editor ticks "I reviewed this" and publishes (`reviewed=true`). The publish gate runs, then `set_word_status` / `set_article_status` / ... records `reviewed_by` and `reviewed_at` |

## How to run the real NVIDIA pre-review

**Option A: on repository content, before anything is imported.** No database is used.

1. In GitHub, add the repository secret `NVIDIA_API_KEY` (Settings → Secrets and variables →
   Actions). Do not paste it anywhere else.
2. Open Actions → "NVIDIA content pre-review (repository batches)" → Run workflow. The
   default limit is 400 items, which covers all 325.
3. Download the `nvidia-prereview` artifact. `prereview_report.md` lists the items needing
   correction, the items with uncertain facts, the blocked items, the items ready for review
   and the items not processed. `content_review_state.json` holds the full result for each
   item. A later run continues from the cached state.

You can also run it on your own computer, from `backend/` with the key in your shell:

    python tools/nvidia_prereview.py --include-phase6
    python tools/nvidia_prereview.py --report-only --include-phase6 --report report.md

**Option B: on content in a database, from the admin app.**

1. Apply migration 024 to the intended database (see the completion report).
2. Deploy the Phase 7.1 API there.
3. Import the batches as before (Review Queue → Import Phase 7 content batches).
4. Open Admin → NVIDIA pre-review, choose a content type and run "Pre-review the next 5".
   Repeat until nothing is left. Open an item to compare the original with each suggestion.

## Test evidence

| Test | Where | Result |
|---|---|---|
| `tests/test_content_review.py` | Backend tests (CI) | passed. Covers payload minimality, hashing, the 15 checks, result validation, dropped suggestion fields, outcome rules and duplicate detection. With a mocked NVIDIA HTTP endpoint: success, falling back from 429 and from invalid JSON, rate limit, 5xx, timeout, invalid JSON, wrong shape, and no call without a key |
| `tests/test_prereview_api.py` | Backend tests (CI) | passed. Covers admin-only access (401 and 403 on every pre-review, import and publish route), honest 503 without NVIDIA, results stored apart from content, resumability, failures storing nothing, compare and accept, publishing still gated, unchanged learner progress and XP, the 503 without migration 024, and the Phase 6 provenance tool |
| `tests/test_pg_prereviews.py` | PostgreSQL job (CI) | passed. RLS on, no client grants, service_role SELECT/INSERT only, unique per content version, shape checks, idempotent, refuses to run without 018 |
| `tests/e2e/api_e2e.py --phase nvidia` | Backend e2e-api job (CI), with a local NVIDIA stand-in | 17/17 passed. The real API, PostgreSQL and PostgREST stored pre-reviews, ran resumably, compared and accepted without approving, and pre-reviewed articles, scenarios and comparisons. Learner data was unchanged, and the key was sent only in the request header |
