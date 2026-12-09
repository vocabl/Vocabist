# Easily Confused Words: content report

Library version `library-2026-12-v1` (`backend/content_batches/library.py`). December 2026.

## Summary

- **149 new comparison sets** in 7 batch files.
- **155 in total**, counting the 6 existing curated sets in `expression_content.py`:
  borrow / lend, say / tell, affect / effect, bring / take, during / while and make / do. These 6
  are unchanged.
- **Status: all 149 new sets are drafts. 0 are published.** They reach learners only after an
  administrator reviews and publishes them.
- **Provenance: `AI_GENERATED`.** No editor has reviewed them yet. They carry no dictionary
  citations and no verification claims.
- **Every set passes** the publish gate (`expressions.comparison_readiness`, run as if reviewed)
  and the library quality checks. `tests/test_content_library.py` checks this in CI.
- **No migration is needed.** Categories are derived from each item's part of speech, so the
  existing `word_comparisons` table stores these sets as they are.

| Batch | File | Sets |
|---|---|---|
| `lib-confused-verbs` | `confused_verbs.py` | 32 |
| `lib-confused-nouns` | `confused_nouns.py` | 27 |
| `lib-confused-adjectives` | `confused_adjectives.py` | 26 |
| `lib-confused-adverbs` | `confused_adverbs.py` | 18 |
| `lib-confused-prepositions` | `confused_prepositions.py` | 16 |
| `lib-confused-spelling` | `confused_spelling.py` | 16 |
| `lib-confused-expressions` | `confused_expressions.py` | 14 |
| **Total new** | | **149** |

## Categories

`comparison_category()` derives the category from the items:

- a set marked as a spelling or sound confusion goes to **Spelling and usage**;
- otherwise, a set whose items share one part of speech goes to that part of speech;
- a set whose items have different parts of speech (such as advice / advise or despite /
  although) also goes to **Spelling and usage**.

| Category | New sets | Existing sets | Total |
|---|---|---|---|
| Verbs | 30 | 5 | 35 |
| Nouns | 19 | 0 | 19 |
| Adjectives | 26 | 0 | 26 |
| Adverbs | 17 | 0 | 17 |
| Prepositions | 15 | 0 | 15 |
| Similar expressions | 15 | 0 | 15 |
| Spelling and usage | 27 | 1 | 28 |
| **Total** | **149** | **6** | **155** |

Batch files and categories differ slightly. For example, `confused_nouns.py` contains spelling
pairs such as desert / dessert, which count under Spelling and usage.

## CEFR distribution (new sets)

| A1 | A2 | B1 | B2 | C1 | C2 | Total |
|---|---|---|---|---|---|---|
| 7 | 37 | 64 | 29 | 12 | 0 | 149 |

The 6 existing sets are A2 (3), B1 (2) and B2 (1).

## Required pairs

All 20 requested pairs are present; the test checks this.

- **Already curated:** borrow / lend, say / tell, affect / effect, bring / take, make / do.
- **New:**
  - accept / except, advice / advise, its / it's, your / you're, then / than, fewer / less;
  - hear / listen, look / see / watch, job / work, fun / funny, economic / economical;
  - sensible / sensitive, beside / besides, rise / raise, lie / lay.

There are 15 three-word sets in total, for example look / see / watch, travel / trip / journey
and their / there / they're.

## What each set contains

- **For each word:** part of speech, meaning, when to use it, grammar pattern, and at least 2
  examples (626 example sentences in total). Every example uses its word; the test checks this.
- **A summary** that explains the difference and any overlap.
- **Common mistakes:** at least 2 wrong / right pairs per set (298 in total).
- **Exercise:** at least 3 gap-fill questions (447 in total). Each has one blank, distinct
  options, one right answer and an explanation. The right option is never printed in the prompt
  (answer-leakage rule). No more than 60% of right answers sit in the first position.
- **Regional notes** on 19 sets, for example Americans saying "on the weekend", "toward",
  "practice" as a verb, and "stove" for cooker.

## Accuracy: overlaps and regional usage

The brief said "Do not create false distinctions". The content handles this in four ways.

- **Pairs with no single-answer exercise were dropped.** Convince / persuade, shut / close and
  stay / remain were removed, because no exercise had only one defensible answer. Lie / lay,
  rise / raise and come / go replaced them.
- **Exercises were rewritten when both options could be right.** Examples: ill / sick, nervous /
  anxious, possible / probable, big / large / great, embarrassed / ashamed, especially /
  specially, for example / such as, and be about to / be going to. Each exercise now tests the
  part of the distinction that has one answer, such as "sick leave", "a nervous breakdown",
  "size large", or a future time ruling out "be about to".
- **Summaries say where words overlap.** Examples: chance / opportunity, fast / quickly, above /
  over, below / under, also / too / as well, but / yet, and anxious / nervous.
- **Contested usage is labelled as contested, not as wrong.** Examples:
  - "less people" is common in speech;
  - "disinterested" is often used to mean "uninterested";
  - "alternate" is used for "alternative" in American English;
  - "farther" and "further" are both used for distance;
  - many speakers say "lay down" for "lie down";
  - "I did good" is informal American speech.

## Constraints the content respects

- **No new set uses the headword "lend".** Word pages link "lend" only to the curated
  borrow-vs-lend set (`test_expressions.py`).
- **No new id repeats an existing id,** and every new id starts with `lib-`.
- **One pair appears twice on purpose.** in / on / at has one set for time and one for places,
  with different titles.

## Quality checks and their limits

The same checks run here as for Real-world English (`library_quality.py`):

- sentence surface checks;
- exercise structure;
- the answer-leakage rule;
- example sentences must use their word.

`uses_word` does not recognise irregular forms (stole, lying, gave). To keep the check
meaningful, examples use base or regular forms, or the full phrase. For example, "I am used to"
is written out instead of "I'm used to".

These checks are not a grammar checker. Editorial review is required before publishing, and the
publish gate enforces it (`AI_NOT_REVIEWED`).

## Review workflow and learner view

- **Admin:** Admin → Content library → Confused words. The steps are the same as for situations:
  preview from the files, import as pending review (`POST /api/admin/library/import {"kind":
  "comparisons"}`), edit as JSON, publish after "I reviewed this", or reject (archive with a
  reason).
- **Learners:** `GET /api/comparisons` now supports `q`, `category`, `level`, `offset` and
  `limit`, and returns `total`, `has_more`, and category and level counts.
  - Each summary includes its `category`.
  - The detail view now also shows part of speech, "When to use it" and every example.
  - The app list has search, category and level chips, and a Load more button.

## Owner actions

- Have an editor review each set before publishing.
- No migration is needed for comparisons.
