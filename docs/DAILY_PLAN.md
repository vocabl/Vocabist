# Daily Learning Engine

Rules live in `backend/daily_plan.py` (pure functions, unit-tested). `server.py` only
reads and writes data. Scheduling (`next_review_at`, mastery, difficulty) stays in
`adaptive_learning.py` and is deterministic; nothing here changes it.

## Local time

Every local-day calculation (plan creation, plan progress, session completion, streak,
weekly consistency, Home summary, daily new-word limit) uses one clock, from
`daily_plan.resolve_tz`:

1. `tz`: the device's IANA zone from `Intl.DateTimeFormat().resolvedOptions().timeZone`.
   DST-aware, so past days are exact (a 23-hour or 25-hour day is handled).
2. `tz_offset`: `Date.getTimezoneOffset()` at request time, always sent as well. It is used
   only if the zone is missing or unknown to the server. Today is correct; a past day across
   a DST change can be off by the size of the change.
3. UTC, only when the app sent neither (very old app versions). `/api/plan/today` reports the
   clock it used in `timezone`.

The app sends both values with every request that depends on the local day
(`src/utils/dailyPlan.ts`: `clockQuery`, `clockBody`). The server image includes the
`tzdata` package in case the base image has no system zone database.

### Stored zone, manual zone and travel

With the preferences in `docs/INTERNATIONAL.md`, a zone chosen in Preferences (manual mode)
overrides the device's zone. In device mode, a changed device zone is remembered. Each answer
records the learner's `local_date`, so a later trip never moves it to another day. The travel
rules are listed in `docs/INTERNATIONAL.md`.

## A completed learning day

A local day counts toward the streak and weekly consistency when all of the following hold:

- Answers are server-scored `answer_submitted` events recorded on that local day.
- They are counted by **distinct word**. A duplicate attempt id is ignored (in-process cache,
  then the stored events), and answering the same word again adds nothing.
- There are at least **5** distinct words (`STREAK_MIN_WORDS`), or every item of that day's
  plan when the plan has fewer items (minimum 1).
- Lesson cards, unscored "use it" sentences, and starting or abandoning a session never count.

When the app sends a clock, the streak advances at most once per local day, continues from
yesterday, and otherwise restarts at 1. A session that does not qualify is still saved; the
streak is simply left unchanged (`day_counted: false`). Older apps without a clock keep the
previous behaviour.

Response times are stored with each answer (`response_time_ms`, capped at 10 minutes). No
decision uses them yet. A speed rule would first need data on real answer times.

## Daily new-word limit

A word is "new" on the learning day stamped on its first scored answer (`new_word`,
`local_date`); older words without a stamp count by their progress row's creation time. Learning days
never move backwards (see the travel-day policy in `docs/INTERNATIONAL.md`).
The free plan allows 8 per local day; Pro has no limit.

| Where | What happens |
|---|---|
| `/mission`, `/practice/overview` | Counts show today's remaining allowance |
| `/plan/today`, `/home/summary`, `/progress/overview` | `new_words_left`: today's remaining allowance (`null` = unlimited), the same value on all three for the same clock. Home and Progress omit it when the answer log cannot be read |
| `/practice/start` (every source: plan, mission, new, level, topic, exam, list, word, saved, ...) and `/practice/build` | Unseen words beyond the remaining allowance are left out; the response has `new_limit_reached: true` |
| `/practice/answer` | A first answer on an unseen word when the limit is used is refused with `409`; nothing is recorded. The check and the write run under a per-user lock, so concurrent answers cannot exceed the limit. The app skips the question and explains why |
| `/plan/today` | Planned new items beyond the remaining allowance (for example after learning topic words first) are `deferred` and not offered, so the plan can still be completed |

The locks are in process memory. The API runs as one uvicorn process; a scaled-out
deployment would need a database-side guard (for example a unique daily counter row).

## Plan storage and integrity

- The plan is frozen per local day and stored as a `daily_plan_created` analytics event: no
  new table, deleted with the account.
- Creation runs under a per-user, per-day lock and re-reads before writing, so concurrent first
  requests store one plan. Across processes, the earliest stored plan wins for everyone.
- If storing fails, the next request rebuilds the plan. New words still cannot refill, because
  the allowance is counted from progress rows.
- Missed days: reviews are capped at the daily target; the rest stays due (`review_backlog`),
  and new words are only added while there is room.
- Words that already have progress (including mastered ones) are never planned as new.
- Completing a session twice records it once (existing session-completion guard).
- After an app or server restart, the stored plan and the recorded answers give the same plan
  and progress.

## Session persistence (assessment)

- **Plan sessions recover on the server already.** Progress comes from recorded answers, so
  "Continue" on any device or after reinstalling serves exactly the remaining items.
- **Other sessions** (topic, saved, list, ...) resume from a device-only snapshot
  (`src/utils/resume.ts`, 18 hours). The server knows the session id and every answer, but not
  the question set.
- **Feasible next phase, using existing structures:** add the items (`word_id`, `mode`,
  `attempt_key`) to the `learning_session_started` event, and add `GET /practice/resume` to
  rebuild unanswered questions with `practice_engine.rebuild_question` (deterministic, already
  used for scoring). The app would then use it when there is no local snapshot. This is a
  separate change to the session flow with its own tests, and it is not included here.
