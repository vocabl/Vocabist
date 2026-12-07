# Phrasal verbs, idioms, expressions and confused words

## Model

- Expressions are **vocabulary**, so they live in `words` (migration 023 adds `entry_type`), not in a second content
  system. They share the review lifecycle, FSRS-6 progress, Smart Review, the knowledge graph, reading matches and
  learning paths.

| Field | Used for |
|---|---|
| `entry_type` | `word` (every existing row), `phrasal_verb`, `idiom`, `expression` |
| `phrasal` | `{verb, particles, transitivity: transitive, intransitive or both, separable: true, false or null}`; phrasal verbs only (DB constraint) |
| `meanings` | separate senses, each with its own example (the existing field) |
| `literal_meaning`, `dialogue`, `regional_notes` | idioms and expressions; regional notes are labelled american, british, canadian, australian or international |
| `practice_items` | drafted questions: `particle`, `order` (object position) and `context` |
| `register`, `collocations`, `grammar_patterns`, `common_mistakes` | existing fields |

- Confused-word comparisons (borrow and lend, say and tell, …) compare two to four words, so they get their own
  editorial table `word_comparisons`, with the article and scenario lifecycle and audit.

## Publish gate (`expressions.expression_problems`, inside `publish_readiness`)

Because the checks run inside `publish_readiness`, every publish route, bulk approval and maintenance promotion
applies them. Blocking problems:
- `INVALID_ENTRY_TYPE`;
- `MALFORMED_PHRASAL`: verb + particles must spell the headword; the particle must be known; transitivity must be
  valid; an intransitive verb cannot be "separable"; a transitive verb must say whether it separates; only phrasal
  verbs may have phrasal grammar;
- `MALFORMED_PRACTICE_ITEM`: 2-4 different options, a valid answer, an explanation, exactly one `____`, and the right
  context option must be this expression;
- `MALFORMED_REGIONAL_NOTE`, `MALFORMED_DIALOGUE`;
- `FORCED_ANTONYM`: idioms and expressions have no opposites.

Example checks now understand inflected and separated phrasal verbs ("gave up", "turn the music down", "looking
forward to"), within one clause and with up to three words in between.

Comparisons (`comparison_readiness`) block on:
- 2-4 different headwords, with one item per headword (meaning, grammar and an example that uses the word);
- at least 3 well-formed questions;
- typical errors where the wrong and right versions differ;
- valid regional notes;
- `AI_NOT_REVIEWED`.

## Repository content (`backend/expression_content.py`, AI-drafted, provenance AI_GENERATED)

These entries were drafted by an AI assistant. Phase 6 called them curated; Phase 7.1 corrected the
provenance to AI_GENERATED, so each needs a person's review before publishing.

| Type | Entries |
|---|---|
| Phrasal verbs (12) | give up, carry on, look after, run into, put off, bring up, turn down, set up, figure out, get along, come across, look forward to |
| Idioms (5) | on the same page, break the ice, a piece of cake, call it a day, under the weather |
| Expressions (3) | it's up to you, no worries, keep in mind |
| Comparisons (6) | borrow vs lend, say vs tell, affect vs effect, bring vs take, during vs while, make vs do |

- Separability follows standard learner's dictionaries: give up, put off, bring up, turn down, set up and figure out
  separate; look after, run into, come across and look forward to do not; carry on and get along take no direct
  object.
- Regional notes are labelled ("carry on" is very common in British English; "figure out" is especially common in
  American English; "no worries" is Australian and now widespread; "loan" is a verb in American English). They are
  never attached to a country setting.
- Correct-answer positions are rotated deterministically, and a test checks that they vary.

## Practice (existing engine, FSRS-6 and answer recording)

| Mode | Skill (Smart Review) | Source |
|---|---|---|
| `multiple_choice` (meaning) | recognition | distractors are other expressions when 4 or more are published |
| `expression_context` | context | `practice_items.context` |
| `particle_choice` | context | `practice_items.particle` (phrasal verbs) |
| `word_order` | context | `practice_items.order` (2 options) |
| `definition_recall` | recall | the meaning, typed |

- Mode choice for expressions: meaning first; then the expression in a situation; then its grammar (particle,
  object position); then recalling the meaning from memory.
- Mastery still needs recall and context evidence (unchanged rule).
- Wrong particle or word-order answers feed a new recommendation, `grammar_gap`.

## Integration

- **Word page:** a "How it's used" block (the separability line, literal meaning, dialogue, labelled regional
  notes), "Easily confused" links and "Practise saying it".
- **Connected words:** editorial `related` links plus comparisons.
- **Learning paths:** goals that need real conversation get a "Phrasal verbs and expressions" stage (up to 4,
  unmastered, started ones first). Plain word stages no longer draw on expressions.
- **Reading:** article words now match inflected and separated expressions; the reader lists "Expressions in this
  text".
- **Practice tab:** "Phrasal verbs & expressions", "Easily confused words" and "Speaking practice".

## Editorial workflow

1. Admin, then Review queue, then "Import curated phrasal verbs & expressions (as REVIEW)"
   (`POST /api/admin/vocabulary/import-expressions`). It goes through `ingest_word`, never overwrites and never
   publishes.
2. Filter by part of speech (phrasal verb, idiom, expression). Edit any field, including the new ones; edits are
   audited.
3. Publish through the normal word gate.
4. For comparisons: Admin, then Confused words, then Import, read each one, then Publish, or Reject with a reason.
   Every status change is audited.
