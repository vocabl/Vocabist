# Adaptive Vocabulary Intelligence (Implemented)

- **Branch:** `feat/m1-adaptive-intelligence`
- **Engine:** [`backend/adaptive_intelligence.py`](../backend/adaptive_intelligence.py) (deterministic, pure Python, zero AI calls)
- **FSRS Authority:** `smart_review` / `fsrs_scheduler` (FSRS-6) remains the **sole authority** for review scheduling and `MASTERED` promotion.

## 1. Error Taxonomy (11 Deterministic Categories)
`meaning_confusion`, `confusable_word_substitution`, `incorrect_contextual_usage`, `collocation_mistake`, `spelling_error`, `pronunciation_mistake`, `recall_failure`, `recognition_failure`, `sentence_construction_error`, `slow_uncertain_response`, `repeated_mistake`.

## 2. Response-Time Intelligence
- Uses `smart_review.SLOW_ANSWER_MS` (`25_000` ms) with mode-specific multipliers (`spelling`: 1.4x, `listening_spelling`: 1.6x, `definition_recall`: 1.6x, `sentence_usage`: 2.0x).
- Missing timing data is reported as `timing_missing`.
- Slow correct answers are recorded as `slow_correct_hesitation`, **never** as knowledge failures.

## 3. Confusion-Pair Detection & Weakness Model
- Requires `CONFUSION_MIN_OCCURRENCES = 2` repeated wrong substitutions before surfacing a confusion pair (never inferred from 1 isolated error).
- Tracks `cross_mode`, `improving` (early vs late half across 4+ interactions), and `verified_relation` (reusing Word DNA `relations.confusing_words`).
- Multi-dimensional weakness model evaluates 9 separate skills (`recognition`, `recall`, `context`, `nuance`, `sentence_construction`, `independent_usage`, `spelling`, `collocations`, `listening`), practice modes, weak words, and general progress — requiring `MIN_SKILL_ATTEMPTS = 5` before displaying a skill percentage or weakness flag.

## 4. APIs (Authenticated, User-Scoped)
- `GET /api/adaptive/insights`
- `GET /api/adaptive/confusion-pairs` (paginated `offset`, `limit`)
- `GET /api/adaptive/weak-words`
- `GET /api/adaptive/remediation`
- `POST /api/adaptive/session/start` (returns `/session?...` target; reuses existing practice engine)
- `GET /api/adaptive/effectiveness?started_at=<ISO>` (7-day pre/post correlation window; `insufficient_data` below 3 pre / 3 post attempts)
- `GET /api/progress/overview` includes lightweight `adaptive_summary`.

## 5. Proposed Database Migration (`033`)
- [`backend/migrations/proposed/033_adaptive_vocabulary_intelligence.sql`](../backend/migrations/proposed/033_adaptive_vocabulary_intelligence.sql) (+ rollback & `verify/033_functional_check.sql`).
- Additive tables: `learner_error_events`, `learner_confusion_pairs`, `learner_remediation_history`, with user FKs, unique idempotency index, and **RLS enabled** (`service_role` only; `anon`/`authenticated` revoked).
- **Not applied to production.**

## 6. Known Limitations
- Adaptive insights currently read from existing `answer_submitted` events and `user_word_progress`; persisting directly into migration `033` tables awaits owner-authorized staging/production migration apply.
- Effectiveness measurement reports 7-day observed correlation, not controlled causal proof.
