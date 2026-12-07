# Reading intelligence

Code: `backend/reading_intelligence.py` (pure). Screens: `app/read/index.tsx` and `app/read/[id].tsx`.

## Recommendations (`GET /api/articles/recommended`)

- Up to 3 unread, published articles, shown as "Picked for you" in Read & Learn and as "Read next" on Home.
- Ranking:
  1. Level fit: the learner's level or one above first, then one below, then the rest.
  2. Not overloaded: more than 6 unknown dictionary words in the text ranks lower.
  3. The learner's goal topics (`learning_paths.GOALS[...]["article_topics"]`).
  4. More words the learner is already learning.
- Every article lists its reasons, for example "At your level (B1)", "Matches your learning goals" or
  "Uses 2 words you are learning".
- Finished articles (`article_completed`) are not recommended again.
- The level filter now offers A1 to C2. Articles exist at every level.

## After reading (`GET /api/articles/{id}/words`)

- Returns the published dictionary words that occur in the article, from its vocabulary notes, multi-word phrases,
  and single words with their inflected forms (`practice_engine.word_forms`).
- Words are split into new, learning and known for this learner, with a practice link (`source=list`, at most 8
  words, new and learning first).
- Vocabulary notes that are not dictionary words are returned as `unlinked_notes`, not linked.
- The reader shows this after the comprehension check: "Your words from this text". The learner can open each word,
  save it, add it to their path from Connected words, or practise them.
- Nothing is added to the dictionary. The endpoint is read-only.

## Counting

- Article completion is the existing `article_completed` event. Progress counts each article once (latest score),
  and paths count it once. Reading awards no XP.

## Tests

`tests/test_reading_intelligence.py` (status split, inflections, phrases, unlinked notes, ranking, overload),
`tests/test_reading_api.py::test_recommended_articles_and_article_words` (route order, published-only, read
articles excluded, read-only).
