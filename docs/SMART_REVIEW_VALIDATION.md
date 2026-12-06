# Smart Review validation (FSRS-6)

Design: `docs/SMART_REVIEW.md`. This document records what was verified and how.
All results are from GitHub Actions (backend `test` and `postgres` jobs, runs
`47694348980` and `47695180446`) unless marked "local".

## Scheduler correctness

| Claim | Evidence |
|---|---|
| Parameters are the 21 published FSRS-6 defaults (decay w20 = 0.1542) | `test_fsrs.py::test_published_fsrs6_default_parameters` |
| Formulas match the official implementation | py-fsrs's own expected values (interval history, memo state, Easy floor) and a step-by-step comparison with the official `fsrs==6.3.4` package over 900 random sequences in 3 configurations, required in CI (`FSRS_REFERENCE_REQUIRED=1`). A deliberately perturbed formula fails 4 of these tests (checked when the port was written) |
| Again / Hard / Good / Easy and relearning | `test_fsrs.py` learning-step and lapse tests; `test_smart_review.py::test_lapse_relearns_in_minutes_and_keeps_history` (Review -> Relearning, 10 minutes, lapse counted, then Review again) |
| Ratings from answers | `test_smart_review.py::test_rating_rules` (12 cases): wrong = Again; recognition, first answer after the lesson, hint, > 25 s, self-rated hard = Hard; recall/context = Good; Easy only from an explicit `self_rating: "easy"` on a correct recall/context answer; fast answers never Easy |
| Python scheduler and SQL queue agree | `test_pg_smart_review.py::test_queue_matches_python_order_caps_and_pages`: identical word order for 6 limit/offset pages over 300 random rows, maintenance cap and `review_counts` equal to `smart_review.breakdown` |

## Server authority and idempotency

| Scenario | Test | Result |
|---|---|---|
| App sends `next_review_at`, `srs_stability`, `status`, `rating`, `xp_gain`, `review_interval` | `test_smart_review_api.py::test_scheduling_fields_sent_by_the_app_are_ignored` | ignored; server time and FSRS values stored; +10 XP |
| Explicit Easy | `test_easy_only_when_the_learner_says_so_and_only_for_recall` | Easy for spelling; Hard for multiple choice; invalid value 422 |
| Learner's time zone | `test_the_learners_time_zone_does_not_change_the_memory_model` | identical stability, difficulty, state and status for New York and Tokyo |
| Mastered word due for maintenance; response lost; app retries after a restart | `test_maintenance_review_is_recorded_once_even_after_a_lost_response` | one progress update, one answer event, +10 XP once, still MASTERED, `first_mastered_at` kept, due again > 30 days out, retry returns the same due date |
| Repeated / concurrent submissions of one answer | `test_pg_answers_and_plans.py`, `test_pg_learning_continuity.py` (20 concurrent copies, two processes, two API instances) | recorded once |
| App closes right after answering | the answer is committed in the same transaction as XP (`record_answer`); reopening shows the server state (`test_learning_sessions_api.py`) | nothing lost, nothing doubled |
| Network fails after the server recorded the answer | retry with the same `attempt_id` returns `duplicate: true` and the stored result (`test_answer_atomic_api.py::test_retry_on_another_instance_returns_the_original_result`) | no second XP |

## Time

| Scenario | Test | Result |
|---|---|---|
| Correct answer after a long gap | `test_simulated_learner_reaches_mastery_only_with_spaced_evidence`, legacy-row tests | stability grows with elapsed time; MASTERED only after a correct answer >= 14 days after the previous one |
| Incorrect after correct | `test_lapse_relearns_in_minutes_and_keeps_history` | relearning, mastery removed, history kept |
| Due exactly at midnight; naive timestamps | `test_due_exactly_at_midnight_and_naive_times` | due at the instant; naive values read as UTC; naive "now" refused by the scheduler |
| DST transitions (Berlin spring forward, New York fall back) | `test_schedules_are_utc_and_unaffected_by_daylight_saving` | intervals are whole UTC days, identical to a week earlier; only the local wall-clock time of the due date moves by the DST hour |
| Time-zone change and travel during a session | `test_learning_sessions_api.py::test_time_zone_change_during_an_unfinished_session`, `test_travel.py` | answers counted once, session keeps its learning day |
| Existing users | `test_pg_upgrade_path.py` | backfill keeps every due date; nobody reset to NEW; legacy MASTERED stays until the first miss |

Scheduling uses UTC instants only; local time zones are used to count learning days
(streaks, daily allowance), never to compute review dates.

## Mastery

`test_smart_review.py`: twelve correct multiple-choice answers in one sitting leave a
word LEARNING with no stability gain; recall evidence with stability < 3 stays
LEARNING; a simulated learner answering every due review correctly with the modes the
engine picks reaches MASTERED on day 32 after 5 reviews, through recall and context
answers. The mode selector asks for the missing evidence (`test_practice_quality.py::
test_modes_ask_for_the_missing_skill_evidence`).

## Performance (CI runner, PostgreSQL 16 container, run `47694348980`)

| Data | Measurement | Median |
|---|---|---|
| 1 student, 1,000 rows (200 due) | `review_queue` 20 rows / `review_counts` | 3.0 ms / 0.4 ms |
| 1 student, 10,000 rows (2,002 due) | same | 13.9 ms / 1.3 ms |
| 1 student, 50,000 rows (10,007 due) | same; old Python full read + sort | 69.0 ms / 5.2 ms; 1,896 ms |
| 1,000 students x 20 rows | one student's queue / counts | 0.70 ms / 0.24 ms |
| 10,000 students x 20 rows (200,598 rows in the table) | one student's queue / counts | 0.67 ms / 0.26 ms |
| 10,000 students | 8 concurrent connections x 25 queue calls | 124 ms wall, 4.2 ms mean per call |

Every plan uses `Bitmap Index Scan on uwp_due_all_idx` (EXPLAIN ANALYZE in the same
run). These are database timings on a shared CI machine, not end-to-end API latency on
Render and Supabase. Timings differ slightly between runs (`docs/SMART_REVIEW.md` lists
an earlier run).

## Remaining limitations

- The memory model uses the published default parameters; no per-user optimisation.
- The app does not yet send `hint_used` or `self_rating`; those ratings are reachable
  through the API only.
- Maintenance is capped per review set (at most 5 mastered words), not per day.
- Other parts of the API still read all progress rows for a student (plan, home,
  progress screens). They are paged past the 1,000-row PostgREST cap but grow linearly
  with a student's vocabulary (measured: 1.9 s for 50,000 rows when sorted in Python).
