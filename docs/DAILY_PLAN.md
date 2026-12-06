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

A word is "new" on the learning day it was started: the learning day of its first scored answer.
One rule (`daily_plan.first_learning_days`) gives that day everywhere (allowance, Home's "new today",
the plan, Progress charts):

1. `user_word_progress.first_learning_day`, written once by the database with the first answer
   (migration 012);
2. otherwise the `local_date` stamped on the word's first answer (`new_word: true`);
3. otherwise (legacy rows) the progress row's creation time in the current clock.

A word counts once, however often or in however many sessions it is answered; duplicate attempts
are ignored. Learning days never move backwards (see the travel-day policy in `docs/INTERNATIONAL.md`).
The free plan allows 8 per learning day; Pro has no limit.

| Where | What happens |
|---|---|
| `/mission`, `/practice/overview` | Counts show today's remaining allowance |
| `/plan/today`, `/home/summary`, `/progress/overview` | `new_words_left`: today's remaining allowance (`null` = unlimited), the same value on all three for the same clock. Home and Progress omit it when the answer log cannot be read. Home's `today.new_words` is the allowance used (limit − `new_words_left`) |
| `/practice/start` (every source: plan, mission, new, level, topic, exam, list, word, saved, ...) and `/practice/build` | Unseen words beyond the remaining allowance are left out; the response has `new_limit_reached: true` |
| `/practice/answer` | The first answer on an unseen word is decided by PostgreSQL (below). Over the limit: `409`, nothing recorded; the app skips the question and explains why. Database unable to decide: `503` "Your answer could not be saved right now. Please try again.", nothing recorded and no slot granted; retrying the same attempt is safe |
| `/plan/today` | Planned new items beyond the remaining allowance (for example after learning topic words first) are `deferred` and not offered, so the plan can still be completed |

The screens' counts are reads; only `/practice/answer` consumes allowance.

### Atomic enforcement in PostgreSQL (migration 012)

With `DB_BACKEND=supabase` (production) the API calls `public.start_new_word` for a first answer on a
word the student has no progress row for. One RPC call is one transaction:

1. `pg_advisory_xact_lock` keyed by the student: decisions for one student run one at a time on
   every API instance; other students are not blocked. The lock ends with the transaction.
2. The same attempt id already recorded → `duplicate`: the recorded result is returned, nothing written.
3. A progress row already exists (started meanwhile) → `exists`: recorded as an ordinary answer.
4. Learning day = the later of the API's learning day and the latest `first_learning_day` already used
   (within two days), so a stale or westward request cannot reopen an earlier day.
5. New words already started that day ≥ limit → `limit` (`409`).
6. Otherwise the progress row (with `first_learning_day`) and the `answer_submitted` event (with that
   `local_date`) are inserted → `started`. Any error rolls back both.

The API passes the learning day it computed with the shared clock; the function only accepts days
from UTC today − 1 to UTC today + 3 and invents no time-zone rule of its own. The unique
`(user_id, word_id)` constraint stops a word from being started twice. XP is added after the commit
(as before, a separate call). The database is the source of truth: there is no in-memory fallback
when it cannot decide.

Tested against a real PostgreSQL 16 server in CI (`tests/test_pg_new_word_allowance.py`): 20
concurrent connections for different words (exactly 8 start), concurrent requests for one word,
retried attempts, nearly and exactly exhausted allowances, four students at once, an open
transaction that blocks only its own student, an injected failure (rollback), learning-day
boundaries, two OS processes with their own connections, and two processes running the real
`/practice/answer` route against the same database.

Assumptions: the default `READ COMMITTED` isolation (PostgREST's default), and that every API
instance uses this function (all instances must run the same release; see deployment order).
Other repositories (`DB_BACKEND=mongo`, `dual`, tests) keep the previous in-process lock, which is
only correct for one API process.

### Deployment order

1. Apply `backend/migrations/012_atomic_new_word_allowance.sql` in the Supabase SQL Editor (it is
   additive and can be run again safely). Migrations 010 and 011 must already be applied.
2. Then deploy the API. An API with this release and no migration 012 refuses every first answer
   on a new word with `503`.
3. Check after step 1, before step 2:
   `SELECT count(*) FROM pg_proc WHERE proname = 'start_new_word';` returns 1. Supabase reloads the
   API schema cache after DDL; if the RPC is reported missing, run `NOTIFY pgrst, 'reload schema';`.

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
