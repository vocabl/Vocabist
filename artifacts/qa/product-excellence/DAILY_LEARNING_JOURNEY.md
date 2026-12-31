# Daily Learning Journey Review & Improvements

## 1. Audited End-to-End Daily Loop

Inspected `backend/daily_plan.py`, `backend/home_summary.py`, `backend/server.py`, `frontend/app/(tabs)/home.tsx`, `frontend/app/plan.tsx`, `frontend/app/session.tsx`, `frontend/src/utils/dailyGoal.ts`, and `frontend/src/utils/dailyPlan.ts`:

1. **Prioritization order enforced in `daily_plan.py` & `home.tsx`:**
   - **Step 1 — Resume unfinished work first:** `pickContinuation` prioritizes any active server or device-cached incomplete session before starting fresh sessions (`home.tsx`).
   - **Step 2 — Due FSRS-6 reviews before new words:** `daily_plan.py` caps daily review load (`review_cap`), rolls remaining reviews cleanly into future days (`review_backlog` with reassuring non-punitive copy: *"N more reviews will come in the next days, so today stays manageable"*), and never forces fixed batches of new words over overdue reviews.
   - **Step 3 — Manageable new words respecting daily budget:** Free daily new-word cap (`8/day`) and learner's `daily_minutes` target (`max(5, round(daily_minutes * 1.2))` words/day) align identically across Home, Practice, Profile, and `home_summary.py`.
   - **Step 4 — Honest Featured Word & Next-Step intelligence:** `home.tsx` surfaces one `WordSpotlight` backed by real `/discover/overview` / `/mission` data and one next recommendation from `/home/next`.
   - **Step 5 — Meaningful Daily Summary:** After finishing a session (`session.tsx`), `DayMetrics` displays distinct **Words practised today**, **New words learned today**, and **Reviews completed today** (never double-counting a new word as a review).

## 2. Learner Friction & Coherence Defect Fixed

- **Learner problem observed:** When a learner completed a learning session in `frontend/app/session.tsx` (line 402) and returned to Home, `session.tsx` invalidated 11 React Query keys (`plan-today`, `home-summary`, `mission`, `progress`, `slipping`, `discover-overview`, `practice-overview`, `words`, `saved`, `exams`, `active-session`), **omitting `'home-next'`**. As a result, Home's *Recommended next step / Active learning path / Reading* card could temporarily show stale pre-session guidance whenever Home skipped immediate focus refetching or cached within `staleTime`.
- **Proposed & implemented solution:** Added `'home-next'` to the `qc.invalidateQueries` key list in `frontend/app/session.tsx`.
- **Expected benefit:** Immediate, consistent synchronization of Home's next recommendation and active path card immediately after completing any practice or review session.
- **Data required / side effects:** None — uses existing `/home/next` endpoint and React Query invalidation.
- **Success metric:** `nextQ.isStale === true` immediately on return from `session.tsx`, ensuring fresh recommendation while enabling rapid tab-switch throttling (`<15s`) without losing post-session freshness.
- **Negative effects checked:** Zero duplicate writes; preserves XP (`+10` / `+2`), FSRS-6 intervals, and local-day timezone bucketing.

## 3. Verification

- `frontend/tests/home.test.mjs`, `frontend/tests/daily-plan.test.mjs`, `frontend/tests/continuity.test.mjs` — all pass inside `npm test` (`451/451`).
- `backend/tests/test_daily_plan.py`, `backend/tests/test_home_summary.py`, `backend/tests/test_home_next_efficiency.py` — all pass in `pytest`.
