# Backfill-3 vs the production similarity floors

Status: offline experiment complete; production search unchanged. Branch `experiment/backfill3-full-index`. It
contains PR #12 (the Similarity Floor Study, where Backfill-3 is defined) merged with `main` at `3f799eb`.

Every number here comes from `tools/backfill3_experiment.py analyze` run on the committed raw file. The generated
tables are `backend/benchmarks/backfill3/results/tables.md`.

## Result

On the held-out test split (96 queries, 24 targets), Backfill-3 improved retrieval of the judged word. The
improvement came entirely from queries where production showed fewer than three results. These are synthetic
queries judged against one word each, so they do not show that the extra words are relevant to a human.

| Test split (limit 20) | Production floors | Backfill-3 | Paired difference [95% CI] |
|---|---|---|---|
| MRR | 0.520 | 0.759 | **+0.239 [+0.165, +0.319]** |
| Recall@1 | 0.458 | 0.646 | +0.188 [+0.115, +0.271] |
| Recall@5 / @10 / @20 | 0.594 / 0.604 / 0.604 | 0.906 / 0.917 / 0.917 | |
| NDCG@10 | 0.541 | 0.799 | |
| Queries with no result | 28 of 96 (29%) | 0 | |
| Results per query | 4.58 | 6.05 | |
| Unjudged results per query | 3.98 | 5.14 | +1.16 [+0.96, +1.35] |
| Judged words gained / lost | | | 30 / 0 |
| Queries ranked better / same / worse | | | 30 / 66 / 0 |

* **When it applies.** Backfill-3 changes only queries where fewer than three semantic results pass the floor. That
  was 62 of 96 test queries and 161 of 240 overall.
* **Where the gain is.**
  * Single-word cues (headword mode, floor 0.30): test MRR 0.271 → 0.726, with 63% of these queries empty under
    production.
  * Short descriptions (description mode, floor 0.25): 0.470 → 0.721.
  * Sentences (floor 0.14): unchanged, because the floor already admits 14–16 results.
* **The development split agrees.** On its 144 queries MRR goes from 0.508 to 0.704 (+0.195 [+0.137, +0.259]), with
  35 judged words gained and none lost. Nothing was tuned on it: k = 3 was fixed in PR #12 before these queries
  existed.
* **No query got worse.** A backfilled word is added only to a semantic list that has fewer than three entries, and
  it ranks below every word production already returned. So no judged word moved down, and no query that returned
  results now returns none.
* **Cost.** About 1.2 additional unjudged words per query on average, and about 1.8 to 2.0 on the queries where the
  backfill applies. On the test split it added 111 unjudged words for 30 recovered judged words. Each search costs
  one extra local RPC when the backfill applies (p50 2.2 ms).

**Recommendation: do not change production on this evidence.**
1. Run the blinded human review from PR #12 on the words Backfill-3 adds. Only that can tell "unjudged" apart from
   "irrelevant".
2. Repeat this experiment on the real ~767-word index, from a staging copy, with real short learner queries.
3. If both support it, propose Backfill-3 as a separately approved code change to `hybrid_search`.

## What was compared

* **A, production:** `hybrid_search` exactly as deployed.
  * Exact, prefix and text stage first.
  * Semantic stage: `public.match_word_embeddings` with floors headword 0.30, description 0.25, sentence 0.14, and
    limit 20 (25 in the secondary analysis, which is what the app requests).
  * Production merge: lexical matches always rank above semantic ones.
* **B, Backfill-3:** the policy of the Similarity Floor Study (`similarity_floor_study.make_backfill_policy(k=3)`,
  unchanged).
  * Same floors.
  * When fewer than 3 semantic results pass the floor, the top 3 by cosine similarity are returned instead.
  * Everything else is identical to A.

The analysis checks its own simulation of A against the real `hybrid_search` output recorded in the collection. It
matches for **240 of 240 queries at limit 20 and 240 of 240 at limit 25**, and the analysis aborts on any mismatch.

## Data

**Corpus: 293 entries, everything the repository holds.** That is the 271 curated words plus the 22 phrase and
expression entries of `content_batches.EXPRESSIONS_P7`. Corpus sha256 is in `analysis.json`.

The target was the ~767-word production index. That index exists only in the production database (the repository
holds only its metadata, `tests/fixtures/embedding_calibration_v2_full/population.json`, with no definitions or
examples to embed). The production database was not accessed, so **the full-index part of the brief is blocked**.
The 293-entry index has fewer near neighbours than production. The likely effect is fewer non-relevant words above
the floor, so the extra unjudged results reported here are probably an underestimate.

**Queries: 240 new ones, in `backend/benchmarks/backfill3/queries.json`** (sha256 `7281be80…cced`).
* 60 targets drawn deterministically (`random.Random(23)`) from the corpus, excluding PR #11's 64 description
  targets.
* Each target has four queries:
  * a single-word cue, which is headword mode;
  * two short paraphrases, which are description mode;
  * one sentence of nine or more tokens, which is sentence mode.
* No query contains the target's headword or a content word of its definition. Eleven listed function words are
  allowed, such as "after" and "than". `load_queries` enforces this and a test checks it.
* All of a target's queries go to the same split, chosen by a hash of the target id: **dev 36 targets / 144 queries,
  test 24 targets / 96 queries**. Paraphrases of one word never appear in both splits.
* The queries were written before any result was seen, by the AI assistant that ran the experiment. **They are
  synthetic.**
* Relevance: one judged word per query. Any other returned word is reported as **unjudged**, not as a false positive.

**Collection: [run 49239362296](https://github.com/vocabl/Vocabist/actions/runs/49239362296)** at commit `1b43b00`.
* 490 embedding calls with the CI key, no errors:
  * 10 passage batches (13,650 tokens);
  * 240 query embeddings each at limit 20 and limit 25.
* Throwaway PostgreSQL 16 + pgvector with migrations 001–024, and a temporary AI state.
* Raw file `backend/benchmarks/backfill3/raw/collect-49239362296.json`, sha256
  `87cfd02384f95bb949701246eaf5d9d57f6abfb278dd7a3bbca64a5587392b5f`.
* The lexical stage matched in 7 of 240 queries and never on the target.

## Results by segment (limit 20)

| Segment | n | MRR A → B | ΔMRR [95% CI] | R@1 A/B | R@5 A/B | R@20 A/B | Empty A/B | Results/query A/B | Unjudged/query A/B |
|---|---|---|---|---|---|---|---|---|---|
| test | 96 | 0.520 → 0.759 | +0.239 [+0.165, +0.319] | 0.458/0.646 | 0.594/0.906 | 0.604/0.917 | 0.292/0 | 4.58/6.05 | 3.98/5.14 |
| test · headword | 24 | 0.271 → 0.726 | +0.455 [+0.278, +0.635] | 0.250/0.625 | 0.292/0.875 | 0.292/0.875 | 0.625/0 | 0.67/3.21 | 0.38/2.33 |
| test · description | 48 | 0.470 → 0.721 | +0.250 [+0.142, +0.368] | 0.396/0.583 | 0.562/0.896 | 0.562/0.896 | 0.271/0 | 1.73/3.33 | 1.17/2.44 |
| test · sentence | 24 | 0.868 → 0.868 | +0.000 | 0.792/0.792 | 0.958/0.958 | 1.000/1.000 | 0/0 | 14.21/14.33 | 13.21/13.33 |
| test · Backfill-3 applies | 62 | 0.363 → 0.733 | +0.370 [+0.263, +0.477] | 0.339/0.629 | 0.387/0.871 | 0.387/0.871 | 0.452/0 | 0.76/3.03 | 0.37/2.16 |
| dev | 144 | 0.508 → 0.704 | +0.195 [+0.137, +0.259] | 0.410/0.569 | 0.632/0.875 | 0.646/0.889 | 0.264/0 | 4.72/6.22 | 4.08/5.33 |
| dev · headword | 36 | 0.333 → 0.706 | +0.373 [+0.232, +0.521] | | | | 0.556/0 | | |
| dev · description | 72 | 0.553 → 0.757 | +0.204 [+0.120, +0.294] | | | | 0.250/0 | | |
| dev · sentence | 36 | 0.594 → 0.594 | +0.000 | | | | 0/0 | | |

At limit 25 the relevance metrics are identical. Only the sentence-mode result counts grow (see `tables.md`).

Precision@k and NDCG are in `analysis.json`. With one judged word per query, Precision@k cannot exceed 1/k, and
every unjudged word counts against it.

## Latency

Measured on the CI runner against a local database. "B" adds the extra no-floor RPC (limit 3) on the queries where
the backfill applies. The figures are milliseconds; Supabase over the network will be slower for both A and B.

| | n | p50 | p95 | max |
|---|---|---|---|---|
| A end to end | 240 | 185.9 | 245.8 | 403.3 |
| B end to end (estimated) | 240 | 187.7 | 247.3 | 403.3 |
| Query embedding (NVIDIA) | 240 | 181.1 | 235.0 | 398.7 |
| Semantic RPC | 240 | 2.5 | 3.1 | 4.0 |
| Extra RPC when the backfill applies | 161 | 2.2 | 3.2 | 6.4 |

## Limitations

* **Not the full index.** 293 entries instead of about 767, as explained under Data.
* **Synthetic queries.** They were written by the AI assistant, and there is no human relevance evidence. Single-word
  cues behave like Visual Capture or synonym look-ups, not necessarily like real learner searches.
* **Unjudged is not irrelevant.** The 111 words Backfill-3 added on the test split are unjudged. A near-synonym (for
  example *pervasive* / *widespread*, both targets) counts as unjudged for the other target's queries.
* **Small subgroups.** The test split has 24 targets. The confidence intervals exclude zero for all, headword and
  description, but they are wide.
* **One collection.** The provider's embeddings are deterministic in practice (PR #12: 123 of 124 repeated vectors
  were identical), but the experiment ran once.

## Reproduction

The analysis is offline and deterministic: no key, network, database or third-party package, about 7 s.

```
cd backend
python tools/backfill3_experiment.py analyze benchmarks/backfill3/raw/collect-49239362296.json \
  --out benchmarks/backfill3/results --check
```

* `.github/workflows/backfill3-analysis.yml` runs the analysis twice with no network and compares both runs with
  the committed outputs.
* `.github/workflows/backfill3-collect.yml` is the bounded live collection. It runs only when
  `backend/benchmarks/backfill3/RUN` changes.
* Tests: `backend/tests/test_backfill3_experiment.py`.

## Production safety

* No deploy, merge, migration, production database or API access, and no customer data.
* No change to the floors, routing, budgets, the Auto-Pinger or embeddings.
* The only live calls were 490 embedding calls with the CI key against a throwaway database.
* Backfill-3 exists only inside the offline analysis tools. Nothing in the application imports them.

## Getting the complete corpus safely (investigation, nothing executed)

The ~767 published words that make up the production index exist only in the production `public.words` table. The
repository has their headwords, levels and parts of speech (`tests/fixtures/embedding_calibration_v2_full/population.json`),
but no definitions or examples. Without those, the production passage text (`build_embedding_text`) cannot be
rebuilt, and a passage that is only the headword would not be representative. The table holds library content, not
learner data. Learner data lives in other tables (progress, sessions, saved words, accounts).

| Option | What it gives | Production access | Risk | Recommendation |
|---|---|---|---|---|
| 1. Repository data only | 293 entries now. Adding the second-edition drafts on `main` (`backend/content_library/v2`: 61 phrasal verbs, 62 idioms and expressions) gives about 416 | none | Not the production index. The drafts are unreviewed (REVIEW) | Do next, on this branch. A larger index, no access needed |
| 2. Owner-gated, read-only, aggregate-only run | The exact production index: published words only, content columns only | one READ ONLY transaction | Low: no copy leaves the runner | **Preferred** for the real full-index result |
| 3. Encrypted content export (the `prod-content-backup.yml` pattern applied to `public.words`) | A reusable snapshot of the library | one READ ONLY transaction | The library ends up in an artifact. It is encrypted, but the repository is public | Only if option 2 is insufficient |

How option 2 would work, modelled on the existing `prod-content-backup.yml` gates:
1. A manual workflow on `main`, in the protected environment `vocabist-production-db` (required reviewer), with a
   typed confirmation and the expected project hash.
2. One `REPEATABLE READ READ ONLY` transaction that selects only the content columns `build_embedding_text` uses
   (id, headword, definitions, meaning, part of speech, example, level, topic, synonyms, antonyms, related, word
   family, exams) from `public.words WHERE status = 'PUBLISHED'`. No other table is read.
3. Embedding happens on the runner into a throwaway PostgreSQL. The `analyze` step runs there. Only `analysis.json`
   and `tables.md` are uploaded, with headwords replaced by opaque ids. The raw similarities, the word list and the
   passages are deleted with the runner.
4. It needs the fresh query set mapped to production word ids. That should work, because the 60 targets come from
   the curated library that production publishes; the run itself must confirm each one is present.

It needs an explicit owner decision and a reviewed workflow. Nothing in this branch reads production, and option 2
is not implemented.
