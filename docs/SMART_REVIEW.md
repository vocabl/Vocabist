# Smart Review (FSRS-6)

Smart Review decides when each word comes back and what "mastered" means. It is
deterministic and makes no AI calls.

## Scheduler

`backend/fsrs_scheduler.py` is a port of the scheduler in
[py-fsrs v6.3.4](https://github.com/open-spaced-repetition/py-fsrs/tree/v6.3.4)
(MIT, attribution in the file): the 21 published FSRS-6 default parameters
(`w20 = 0.1542` is the trainable decay that FSRS-5 does not have), the same formulas,
state machine (Learning / Review / Relearning) and fuzz ranges.

How it is verified (`backend/tests/test_fsrs.py`):

- the expected values from py-fsrs's own test suite: interval history
  `[0, 2, 11, 46, 163, 498, 0, 0, 2, 4, 7, 12, 21]`, stability 53.62691 and
  difficulty 6.3574867 for the memo-state sequence, difficulty 1.0 after ten Easy reviews;
- in CI, a step-by-step comparison with the official `fsrs==6.3.4` package (installed
  in the test job only, `FSRS_REFERENCE_REQUIRED=1` so it cannot be skipped) over 900
  random review sequences in three configurations: state, step, stability,
  difficulty, due date and retrievability must match.

One deliberate difference: fuzz is derived from a SHA-256 of
`user_id:word_id:attempt_id`, not `random()`, so a retried answer gets the same due
date on every server. The fuzz range is the reference one.

Vocabulary configuration (`vocab_scheduler()`): desired retention 0.90
(`FSRS_DESIRED_RETENTION`, bounded to 0.80-0.97), no learning steps (a new word gets
a day-based interval from its first answer; sessions already repeat new words within
the day), one 10-minute relearning step after a lapse, maximum interval 1,825 days
(`FSRS_MAX_INTERVAL_DAYS`).

## From an answer to a rating (`smart_review.rating_for`)

| Answer | Rating |
|---|---|
| Wrong | Again |
| Right, but recognition only (multiple choice, true/false, synonym/antonym choice, word recognition, confusing words, word family, listening choice) | Hard |
| Right, first answer straight after the lesson card | Hard |
| Right with a hint (`hint_used`), or slower than 25 s, or the learner says "hard" | Hard |
| Right, recall (spelling, listening spelling) or context (fill the blank, sentence completion, context choice, word usage) | Good |
| Right recall/context answer **and** the learner says it was easy (`self_rating: "easy"`) | Easy |

Speed alone never gives Easy. The rating and the skill are stored with each answer
event (`rating`, `skill`).

## Mastery stages

| Stage | Status (unchanged names) | Evidence |
|---|---|---|
| Exposure | SEEN | answered, never right |
| Recognition | LEARNING | a right answer |
| Independent recall | LEARNING / RECALLING | a right recall answer; RECALLING also needs FSRS stability >= 3 days and a right last answer |
| Contextual use | RECALLING | right recall and right context answers |
| Long-term retention | MASTERED | stability >= 21 days, recall and context evidence, a right answer after a gap of at least 14 days, no miss in the last 3 answers |

A miss removes MASTERED (the word relearns); `first_mastered_at` keeps the first
time it was mastered, so "mastered now" and "mastered at some point" are reported
separately. Words that were MASTERED under the old engine keep the status
(`skills.legacy_mastered`) until their first miss.

The question modes follow the evidence (`practice_engine.select_practice_mode`): a
word recognised twice but never recalled is asked to be spelled; a recalled word
with no context answer is asked in context. A simulated learner who answers every
due review correctly reaches MASTERED after about a month and five reviews
(`tests/test_smart_review.py`).

The display scores (mastery %, confidence) still come from
`adaptive_learning.update_progress`; XP (10 right, 2 wrong) and the five-words
streak rule are unchanged.

## Review queue

- Due = `next_review_at <= now`, **including mastered words** (before 017 they were
  never reviewed again). Mastered words are maintenance review: at most 30 % of a
  set and never more than 5 (`MAINTENANCE_SHARE`, `MAINTENANCE_MAX`).
- Order: lowest predicted recall first, then the longest-waiting, then word id.
- PostgreSQL: `public.review_queue(user, now, limit, offset, maintenance_cap)` and
  `public.review_counts(user, now)`; the API falls back to the same order in Python
  (`smart_review.build_queue`) on other backends or if the function is missing.
  A CI test checks that SQL and Python give identical pages.
- `GET /api/review/queue?limit=20&offset=0` (limit 1-100), `POST /api/practice/start?source=smart`
  (also `source=review`), review counts in `/plan/today` (`review_breakdown`),
  `/practice/overview` and `/home/summary`.
- Supabase reads of all progress rows are paged (1,000 rows per request), so the
  PostgREST row limit no longer truncates them silently.

Measured on the CI runner (GitHub-hosted `ubuntu-24.04`, `pgvector/pgvector:pg16`
container, one student, about 20 % of rows due, median of 7 runs, run
`47690455091`):

| Progress rows | Due rows | `review_queue` (20 rows) | page 11 | `review_counts` | Old way: read all rows + sort in Python |
|---|---|---|---|---|---|
| 1,000 | 200 | 2.4 ms | 1.4 ms | 0.3 ms | 26 ms |
| 10,000 | 2,002 | 11.8 ms | 11.8 ms | 1.1 ms | 286 ms |
| 50,000 | 10,007 | 55.6 ms | 54.8 ms | 4.2 ms | 1,593 ms |

The due rows are read through the new index (`Bitmap Index Scan on uwp_due_all_idx`
at every size, from `EXPLAIN (ANALYZE, BUFFERS)` in the same run). The cost grows with the number of *due* rows, because each
needs its retrievability computed before ordering. These are database timings on a
CI machine, not end-to-end API latency on Render/Supabase.

## Migration 017

Additive. Backfill only for rows with `scheduler_version` NULL and at least one
answer: stability = old interval (min 1 day), difficulty = 1 + 9 x old difficulty,
state Review, **`next_review_at` kept** (no student is reset to NEW, no word becomes
due because of the migration), skill counts from recorded answer events,
`scheduler_version = 1`. `record_answer` is replaced with the same signature and
writes the new columns; when an older API sends none, the stored values are kept.

Deployment order: run 016, then 017 (Supabase SQL editor), then deploy the API.
The current API keeps working on a database with 017 applied. Rollback: roll the
API back; then, if wanted, re-run 013's `record_answer` definition. The columns can
stay.
