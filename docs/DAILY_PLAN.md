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
`(user_id, word_id)` constraint stops a word from being started twice. Since migration 013 the same
steps run inside `record_answer`, together with the answer's XP (next section). The database is the source of truth: there is no in-memory fallback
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

### Answers, XP and attempt ids (migration 013)

With `DB_BACKEND=supabase` every scored answer, on a new or an already started word, goes through
`public.record_answer` (one RPC call = one transaction). `start_new_word` (012) is no longer called
by this release; it stays in the database for API instances still running the previous release.

| | |
|---|---|
| Transaction | One call: progress row (insert or update), `answer_submitted` event with `xp_gain`, `users.xp` and `profiles.xp`, `word_mastered` event when mastered |
| Lock | `pg_advisory_xact_lock` per student (same key as 012, so both functions serialise during a rolling deploy); other students never wait. `lock_timeout = 5s` |
| Unique key | `analytics_answer_attempt_unique`: `(user_id, props->>'attempt_id')` for answer events that carry `xp_gain` (written only by `record_answer`); older events are checked by lookup under the same lock |
| Idempotency key | The attempt id the server issues with each question (`{session_id}:{n}`), validated (`^[A-Za-z0-9:_.-]{6,120}$`) and scoped to the signed-in student. The app already sends it and keeps it across app restarts |
| Lost updates | The API computes the update from the row it read and passes its `times_seen`; if another answer landed first the database returns `stale` and the API re-reads and recomputes (up to 5 times) |
| Retry | Same attempt again (any instance, after a timeout or a restart): `duplicate`, the recorded answer is returned, nothing is written. Response: `duplicate: true`, `xp_gain: 0` (added by this request), `xp_awarded` (what the attempt earned) |
| Rollback | Any failed write (progress, ledger row, either XP balance) undoes all of them |
| Failure response | `503` "Your answer could not be saved right now. Please try again."; nothing was recorded. `409` for the new-word limit |
| Recovery | None needed: there is no partial state. A retry of the same attempt either finds it recorded or records it once |

**XP.** The answer event's `xp_gain` is the XP ledger; the balances are updated in the same transaction,
so they cannot diverge for answers recorded by `record_answer`. XP from before migration 013 has no
ledger rows. For any student, `profiles.xp` = XP before 013 + the ledger sum since:

```sql
SELECT COALESCE(sum((props->>'xp_gain')::int), 0) FROM analytics_events
WHERE user_id = $1 AND event = 'answer_submitted' AND props ? 'xp_gain';
```

XP values are unchanged (10 correct, 2 incorrect). Session completion awards no XP.

**Older apps** that send no attempt id: each request is a separate answer. Updates are never lost
(the `times_seen` check), but a network retry from such an app can be recorded twice, as before.

### Daily plan creation (migration 013)

`public.get_or_create_daily_plan(user, learning_day, plan)` with the unique index
`analytics_daily_plan_unique` on `(user_id, props->>'plan_date')` for `daily_plan_created` events:

| | |
|---|---|
| Transaction | One call: `INSERT … ON CONFLICT DO NOTHING`, then read the stored plan |
| Lock | The unique index: a concurrent second insert waits for the first, then does nothing. `lock_timeout = 5s` |
| Unique key / idempotency key | (student, learning day). The learning day is the API's (`effective_learning_day`), so different ways of sending the same clock and westward travel resolve to the same plan |
| Retry | Returns the stored plan (`status: existing`); the stored plan is never changed |
| Failure response | `503` "Today's plan could not be loaded right now. Please try again." (no unstored plan is shown) |

The plan is composed in the API before the call (no transaction is open while composing). Every
caller gets the stored plan; `/plan/today` returns its `plan_id` (the event id). A stored plan in an
older plan format is shown as a fresh, unstored plan.

### Session completion (migration 014)

`/practice/complete` with `DB_BACKEND=supabase` goes through `public.complete_session` (one RPC call =
one transaction).

| | |
|---|---|
| Eligibility (API, before the call) | Only answers this student recorded in this session count (never client counts). No recorded answers (not started, empty, expired, or another student's session id): `recorded: false`, nothing written. The learning day and whether the day qualifies for the streak use the existing rules (learning day, 5 distinct words or the whole plan) |
| Transaction | Lock the student's `users` row, then `profiles` row (`FOR UPDATE`; the same order as `record_answer`, so they cannot deadlock); if the session already has a completion → `duplicate`; else apply the streak rule (`daily_plan.next_streak`) to the locked row, update `profiles` and `users.streak`, insert the `study_sessions` row and the `learning_session_completed` event with the stored `result` |
| Unique key | `analytics_session_completed_unique`: `(user_id, props->>'session_id')` for completion events with a stored `result`; older completion events are found by lookup (`analytics_session_completed_lookup`) under the same lock and are never changed |
| Idempotency key | (signed-in student, session id). The session id is issued by `/practice/start`; older apps send it too. The user id always comes from the session token |
| Retry | Any instance, after a timeout, an app restart or a server restart: the stored result is returned unchanged (`streak`, `summary`, `day_counted`, original `completed_at`) with `already_completed: true`. A completion stored before 014 returns the current streak, as before |
| Rollback | Any failed write undoes the streak update, the session row and the event |
| Failure response | `503` "Your session could not be finished right now. Please try again." when answers, the learning day or the database result cannot be established; nothing was written |
| Serialisation | One student's completions run one at a time (their streak is one row); other students never wait. `lock_timeout = 5s` |

Guarantees: at most one persisted completion (one `study_sessions` row, one completion event, one
streak update) per (student, session); idempotent retries; one stored result. Completion awards no XP.
Plan progress and weekly activity are not written by completion: they are derived from the recorded
answers and started sessions, so a repeated completion cannot change them. The streak still advances
at most once per learning day, and an earlier learning day (after flying west) never changes it.

The app does not retry a failed completion by itself (it shows its local summary); a later completed
session on the same learning day still counts the day.

### Deployment order

1. Apply, in the Supabase SQL Editor, in order (each is additive and can be run again safely;
   010 and 011 must already be applied):
   1. `backend/migrations/012_atomic_new_word_allowance.sql`
   2. `backend/migrations/013_atomic_answers_xp_and_daily_plans.sql`. It stops without changing
      anything if a student already has two stored plans for one day; the message gives the query
      to inspect them.
   3. `backend/migrations/014_atomic_session_completion.sql`. Historical duplicate completion events
      are reported with a NOTICE and kept unchanged; they do not block it.
   4. `backend/migrations/015_universal_learning_continuity.sql` (stored, resumable sessions;
      `docs/LEARNING_CONTINUITY.md`).
2. Check: `SELECT proname FROM pg_proc WHERE proname IN ('start_new_word', 'record_answer',
   'get_or_create_daily_plan', 'complete_session', 'create_learning_session', 'record_session_answer',
   'skip_session_item', 'abandon_learning_session', 'complete_learning_session',
   'touch_learning_session');` returns 10 rows. Supabase reloads the API schema cache after DDL; if an
   RPC is reported missing, run `NOTIFY pgrst, 'reload schema';`.
3. Then deploy the API. This release without 012–015 refuses answers, new plans, session starts and
   session completions with `503`.

## Plan storage and integrity

- The plan is frozen per learning day and stored as a `daily_plan_created` analytics event: no
  new table, deleted with the account.
- With PostgreSQL the database keeps exactly one per (student, learning day) on every API instance
  (above). Other repositories (MongoDB, tests) use an in-process lock and the earliest stored plan.
- Missed days: reviews are capped at the daily target; the rest stays due (`review_backlog`),
  and new words are only added while there is room.
- Words that already have progress (including mastered ones) are never planned as new.
- Completing a session twice records it once, on any number of API instances (above).
- After an app or server restart, the stored plan and the recorded answers give the same plan
  and progress.

### Remaining limitations

- Older apps without attempt ids: see above.
- MongoDB / dual backends keep the in-process locks (one API process only).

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
