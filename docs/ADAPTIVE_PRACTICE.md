# Adaptive practice

There is no new scheduler:
- FSRS-6 (`smart_review.py`) schedules reviews.
- `practice_engine.select_practice_mode` picks the question mode from learner state. This existing logic covers
  skill balance, recent errors, long gaps and confusable pairs.
- The answer endpoint decides correctness, progress and XP.

Phase 5 adds evidence, explanations and recommendations on top.

## Confusion evidence

- When a wrong answer is exactly the headword of another published word, the `answer_submitted` event stores
  `confused_with: <word id>`.
- Only a word id is stored: never the learner's free text, and never for definition options.
- The value is set by the server (a pydantic private attribute), so the client cannot send it.

## Recommendations (`backend/practice_recommendations.py`, `GET /api/practice/recommendations`)

| Kind | Evidence | Exercise (existing mode) |
|---|---|---|
| review | FSRS due / overdue | Smart Review session |
| struggling | 2 misses in the last 3 answers | weak-words session |
| confusion | the learner chose word B for word A 2+ times in 30 days | meaning discrimination (`multiple_choice`) |
| path | current stage of the active path | that stage |
| recall_gap | recognised 2+ times (`skills.recognition`), never recalled | independent recall (`spelling`) |
| context_gap | recalled, never used in context | contextual use (`fill_blank`) |
| use_it | RECALLING/MASTERED, no sentence written | sentence writing (word page) |
| listening_gap | listening accuracy below 60 % over 5+ answers | listening session |

Each recommendation has a `reason` that names its evidence, for example "You mixed up these two words 3 times in
the last 30 days."
- A new learner gets no recommendations.
- `minutes` (time available) caps the words per activity; the Home call uses the daily minutes.
- Only published words are recommended. The endpoint is read-only.

## Explaining a question

- Every adaptively chosen question carries `why`, mapped from the engine's reason codes. For example
  "You recognise this word. Now recall it without options."
- `why` never contains the answer or scheduler terms. The session screen shows it under the prompt.

## Session behaviour (unchanged and verified)

- The question order is fixed by the server when the session starts.
- Missed words come back with a recap card (`reinforce`).
- Attempt ids make retries idempotent, so XP is never added twice.
- Answers are never sent before answering when sessions are stored (migration 015).
- FSRS rating rules were not changed.

## Tests

`tests/test_practice_recommendations.py` (pure: evidence thresholds, no fake advice, time cap, no jargon),
`tests/test_recommendations_api.py` (confusion is recorded, definitions and right answers carry none, `why`
reveals nothing, read-only), existing FSRS and session suites.
