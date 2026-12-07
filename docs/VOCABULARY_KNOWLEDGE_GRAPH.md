# Vocabulary knowledge graph

`backend/knowledge_graph.py` (pure) and `GET /api/words/{id}/connections`; screen `app/connections/[id].tsx`,
opened from the word page ("Explore connected words and what you know").

## Relationships

Built only from data an editor stored on the word. There is no new table and nothing is inferred.

| Type | Source | Shown as |
|---|---|---|
| synonyms | `relations.synonyms` | Similar meaning |
| near-synonyms | `relations.synonyms` entries with `approximate: true` | Similar meaning, marked "(near)" |
| antonyms | `relations.antonyms` | Opposite meaning |
| confusing_words | `relations.confusing_words` | Often confused |
| related | `relations.related` | Related ideas |
| word_family | `word_family` | Same word family |
| topic | both words have the same `topic` | Same topic (at most 6) |
| collocations | `collocations` (phrases, not words) | Words it goes with |

Not stored, so not shown: phrasal verbs, related expressions, subject areas beyond `topic` and `domains`, and
"used in similar contexts". They would need reviewed editorial data first.

## Validation (`resolve_edges`, `graph_integrity`)

- A target must be a **published** word, matched by `ref` or headword. Anything else is counted as `unresolved`
  and not shown, so unpublished vocabulary is never exposed.
- Self-references and duplicates are dropped and counted.
- A word listed as both similar and opposite is a `conflicting_type`: it is dropped from both, not guessed.
- If the same word appears under two other types, only the first (stronger) type is kept.
- New blocking publish rule `SELF_RELATION`: the word in its own antonyms, related or confused words.
  The existing `SELF_SYNONYM` and `FAMILY_INCLUDES_WORD` rules already cover synonyms and families.
- Word bank fixes found by the new check: `order`, `schedule`, `encounter` and `postulate` listed themselves under
  `related`, and `encounter` listed its inflection `encountered`.

## Learner states

Derived from existing data only: `user_word_progress` (status, recent results, FSRS `next_review_at`), saved
words and `word_viewed` events. There is no second mastery system.

| State | Rule |
|---|---|
| new | never answered, not saved, not viewed in 90 days |
| discovered | viewed, not answered |
| saved | saved, not answered |
| learning | answered, not RECALLING/MASTERED |
| struggling | 2 misses in the last 3 answers |
| approaching_mastery | RECALLING |
| mastered | MASTERED, not due |
| maintenance | MASTERED and FSRS review due |

## Privacy and access

- Progress is read for the signed-in user only (`test_connections_are_personal_published_only_and_user_scoped`).
- A non-published word returns 404, the same rule as the word page.

## Tests

`tests/test_knowledge_graph.py` (states, edge validation, conflicts, near-synonyms, the repository's seed and word
bank have no self-references or conflicts), `tests/test_discovery_api.py` (API), `tests/test_content_quality.py`
(`SELF_RELATION`), `frontend/tests/phase5.test.mjs`.
