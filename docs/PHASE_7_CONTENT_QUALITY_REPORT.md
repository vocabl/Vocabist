# Phase 7 content quality report

Exact counts for the Phase 7 content in `backend/content_batches/`, produced by
`python backend/tools/content_audit.py --markdown` (the batch sections are copied below
unchanged) plus the article and scenario checks. The report describes repository content,
not a database: nothing has been imported into production.

## Provenance

Every Phase 7 entry was drafted by the AI assistant that implemented this phase. It is stored
as provenance **AI_GENERATED**, so it imports as **REVIEW** and the publish gate blocks it with
`AI_NOT_REVIEWED` until an editor ticks "I reviewed this" and every other check passes.
Nothing is published by an import.

**Correction for Phase 6.** The Phase 6 expressions, comparisons and scenarios
(`expression_content.py`, `scenario_content.py`) were labelled CURATED, "not AI-generated".
They were also written by the assistant. Their provenance value was not changed in this phase
(changing it would alter already-reviewed rows and Phase 6 tests), but editors should treat
them with the same care as AI-generated content. Re-labelling them is listed as a manual step
in the completion report.

## Totals

| Type | Entries | By level |
|---|---|---|
| Words | 251 | A1 51, A2 50, B1 75, B2 50, C1 15, C2 10 |
| Phrasal verbs | 10 | A2 4, B1 3, B2 3 |
| Idioms | 6 | B2 2, C1 3, C2 1 |
| Expressions | 6 | A1 1, A2 2, B1 2, B2 1 |
| Reading articles | 6 | A1 1, A2 1, B1 1, B2 1, C1 1, C2 1 |
| Scenarios | 8 | A1 2, A2 1, B1 1, B2 2, C1 1, C2 1 |

Targets in the brief were about 100 A1–A2, 75 B1, 50 B2 and 25 C1–C2 entries. The word
batches meet them exactly or by one (A1–A2 has 101).

Published now: **0**. Awaiting review after import: **all of the above**.

## What the entries contain

| Field | Entries with it (of 273) |
|---|---|
| Simple definition and example | 273 |
| Easy example | 273 |
| Senses (`meanings`) | 273 (more than one sense: 49) |
| Collocations | 261 |
| Register | 273 |
| Grammar patterns | 67 |
| Common mistakes | 35 |
| Regional notes (US/UK etc.) | 22 |
| Antonyms | 16 |
| Synonyms | 0 |
| Confusing words | 9 |
| IPA | 0 |

Deliberately left empty rather than invented: IPA (no verified source was available),
synonyms, most antonyms (only clear pairs such as cheap/expensive and increase/decrease are
listed), etymologies, and regional notes except where the US/UK difference is well known.
International English is the default; no entry is specific to one country.

Topics (the six existing slugs): everyday 105, business 69, society 51, academic 30, emotions 11, science 7.
Subject areas (`domains`): work 104, everyday 70, education 39, society 37, social 30, travel 28, health 22, technology 21, business 16, emotions 12, reading 10, science 10, writing 3.

## Word and expression batches (content audit)

## content_batches/p7-words-a1-a2

- Entries: **101**
- Publishable now (gate passes): **0**
- Would pass once a person reviews it (only `AI_NOT_REVIEWED` blocks): **101**
- CEFR: A1 51, A2 50
- Part of speech: adjective 15, noun 54, verb 32
- Entry types: word 101

| Check | Kind | Entries |
|---|---|---|
| `AI_NOT_REVIEWED` | blocking | 101 |
| `RELATION_UNRESOLVED` | warning | 8 |
| `SINGLE_SENSE_ONLY` | audit | 80 |
| `NO_GRAMMAR_PATTERNS` | audit | 79 |

## content_batches/p7-words-b1

- Entries: **75**
- Publishable now (gate passes): **0**
- Would pass once a person reviews it (only `AI_NOT_REVIEWED` blocks): **75**
- CEFR: B1 75
- Part of speech: adjective 13, noun 35, verb 27
- Entry types: word 75

| Check | Kind | Entries |
|---|---|---|
| `AI_NOT_REVIEWED` | blocking | 75 |
| `RELATION_UNRESOLVED` | warning | 2 |
| `SINGLE_SENSE_ONLY` | audit | 59 |
| `NO_GRAMMAR_PATTERNS` | audit | 52 |

## content_batches/p7-words-b2

- Entries: **50**
- Publishable now (gate passes): **0**
- Would pass once a person reviews it (only `AI_NOT_REVIEWED` blocks): **50**
- CEFR: B2 50
- Part of speech: adjective 15, noun 15, verb 20
- Entry types: word 50

| Check | Kind | Entries |
|---|---|---|
| `AI_NOT_REVIEWED` | blocking | 50 |
| `RELATION_UNRESOLVED` | warning | 1 |
| `SINGLE_SENSE_ONLY` | audit | 41 |
| `NO_GRAMMAR_PATTERNS` | audit | 33 |

## content_batches/p7-words-c1-c2

- Entries: **25**
- Publishable now (gate passes): **0**
- Would pass once a person reviews it (only `AI_NOT_REVIEWED` blocks): **25**
- CEFR: C1 15, C2 10
- Part of speech: adjective 20, noun 3, verb 2
- Entry types: word 25

| Check | Kind | Entries |
|---|---|---|
| `AI_NOT_REVIEWED` | blocking | 25 |
| `RELATION_UNRESOLVED` | warning | 1 |
| `SINGLE_SENSE_ONLY` | audit | 24 |
| `NO_GRAMMAR_PATTERNS` | audit | 21 |

## content_batches/p7-expressions

- Entries: **22**
- Publishable now (gate passes): **0**
- Would pass once a person reviews it (only `AI_NOT_REVIEWED` blocks): **22**
- CEFR: A1 1, A2 6, B1 5, B2 6, C1 3, C2 1
- Part of speech: expression 6, idiom 6, phrasal verb 10
- Entry types: phrasal_verb 10, expression 6, idiom 6

| Check | Kind | Entries |
|---|---|---|
| `AI_NOT_REVIEWED` | blocking | 22 |
| `RELATION_UNRESOLVED` | warning | 2 |
| `NO_GRAMMAR_PATTERNS` | audit | 21 |
| `SINGLE_SENSE_ONLY` | audit | 20 |

## Reading articles

All pass `article_readiness(..., reviewed=True)`; without review they are blocked by
`AI_NOT_REVIEWED`. Answer positions are rotated so the right option is not always first.

| Id | Level | Topic | Words | Questions | Vocabulary notes |
|---|---|---|---|---|---|
| `a-new-phone` | A1 | everyday | 104 | 3 | 2 |
| `getting-around-a-new-city` | A2 | everyday | 126 | 3 | 2 |
| `working-well-in-a-team` | B1 | business | 132 | 3 | 3 |
| `how-false-news-spreads` | B2 | society | 170 | 3 | 3 |
| `the-real-cost-of-free-apps` | C1 | business | 165 | 3 | 4 |
| `the-myth-of-multitasking` | C2 | academic | 183 | 3 | 4 |

## Scenarios

All pass `scenarios.readiness(..., reviewed=True)` and are blocked without review.

| Id | Level | Category | Dialogue lines | Questions | Reply tasks |
|---|---|---|---|---|---|
| `introducing-yourself` | A1 | meeting_people | 6 | 4 | 1 |
| `asking-for-directions` | A1 | travel | 5 | 4 | 1 |
| `booking-a-room` | A2 | travel | 5 | 4 | 1 |
| `a-job-interview` | B1 | workplace | 6 | 4 | 1 |
| `sharing-your-opinion` | B2 | social | 5 | 4 | 1 |
| `clearing-up-a-misunderstanding` | B2 | problem_solving | 6 | 4 | 1 |
| `negotiating-a-deadline` | C1 | meetings | 6 | 4 | 1 |
| `a-seminar-discussion` | C2 | education | 6 | 4 | 1 |

## Checks run

- `tests/test_phase7_content.py`: level targets, provenance, no duplicate headwords within the
  batches or against the seed words and Phase 6 expressions (273 unique headwords), every
  entry blocked before review and publishable after, topics are existing slugs, no IPA,
  phrasal-verb grammar, articles and scenarios through their gates, varied answer positions.
- `tests/test_phase7_api.py`: imports through the admin API create REVIEW rows only, never
  overwrite, never publish, and learners cannot see the items until an editor publishes them.

Other sources in the audit (unchanged in Phase 7): `seed_data.WORDS`, `word_bank.json`, `expression_content.EXPRESSIONS`.
