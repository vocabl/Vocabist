# Learning continuity (practice sessions stored on the server)

A practice session can be continued on any device signed in to the same account: after
closing the app, losing the connection, restarting the phone, reinstalling, or on another
phone (Android or iOS). The server is the source of truth (migration
`015_universal_learning_continuity.sql`).

## What is stored, and where

| Data | Where | Notes |
|---|---|---|
| Session id, attempt keys | Issued by `/practice/start` as before (`s<ms>_<hex>`, `<session_id>:<position>`) | Unchanged |
| Ordered questions (wording, options, order, lesson card) | `learning_sessions.questions` | A snapshot: distractors are random, and word content can change. The correct answer is stored but never sent for an unanswered item |
| Which items are answered (and right/wrong), skipped | `learning_sessions.answered`, `skipped` | Updated in the same transaction as the answer |
| Status, revision, learning day, zone, source/plan, timestamps | `learning_sessions` | `active`, `completed`, `abandoned`; server times only |
| Answers, XP, progress, allowance | `analytics_events`, `user_word_progress`, `users`/`profiles` (013) | Unchanged; not copied |
| Completion, streak | `study_sessions`, completion event, `profiles` (014) | Unchanged; the stored result is also kept on the session |

No device id is involved. The copy kept on the device (`src/utils/resume.ts`) is only an
offline fallback; the server's state always wins when it can be reached.

## Lifecycle

- **active**: started; continues until completed or discarded. There is no expiry: an
  unfinished session can be continued days later. (Answers older than three days are not
  re-read for the completion summary; see limitations.)
- **completed**: `/practice/complete` succeeded (014). It is never reopened; every device
  gets the stored result.
- **abandoned**: the student discarded it. Answers, XP and streaks already recorded stay.

## API (all require the existing session token; another student's session id is "not found")

| Request | Behaviour |
|---|---|
| `POST /practice/start?…&request_id=<id>&include_answers=0` | Stores the session. A retry with the same `request_id` returns the stored session (`already_started: true`), even if rebuilding would now give different words. `include_answers=0` leaves answers out (current app); older apps get them as before |
| `GET /practice/sessions/active` | The most recently used `active` session with at least one answer, or `null`. `stored_sessions: false` on servers without 015 |
| `GET /practice/sessions/{id}` | Any of the student's sessions, with items (answers only for answered items) |
| `POST /practice/sessions/{id}/resume` | Same, and records activity (at most once a minute). Changes no answer, XP or streak and no revision |
| `POST /practice/answer` | Unchanged request. For a stored session the response adds `session` (revision, counts, `next_position`). The item must be the one at that position (`409` otherwise); a finished session accepts no new answer (`409 "This session is already finished."`), a repeat of an answered item returns its recorded result |
| `POST /practice/sessions/{id}/skip` `{position}` | Passes an item without an answer (skip button, unscored "use it" step). Idempotent; never undoes an answer. The new-word limit skips the item automatically |
| `POST /practice/sessions/{id}/abandon` `{expected_revision}` | Discards it. Needs the current revision: `409` with the current state if progress was made elsewhere |
| `POST /practice/complete` | Unchanged; also marks the session `completed` in the same transaction. Partial completion stays allowed (as before): the app finishes at the end of the list |

## Concurrency and idempotency

| Operation | Transaction | Lock | Key | Retry |
|---|---|---|---|---|
| Start | `create_learning_session` | unique indexes | `(user, request_id)`, session id | returns the stored session |
| Answer | `record_session_answer` → `record_answer` | session row `FOR UPDATE`, then 013's locks | `(user, attempt id)` (013); item = position | returns the recorded result, `xp_gain: 0` |
| Skip | `skip_session_item` | session row | position | no change |
| Abandon | `abandon_learning_session` | session row | expected revision | `409` on a stale revision; repeat returns `abandoned` |
| Complete | `complete_learning_session` → `complete_session` | session row, then users/profiles (014) | `(user, session id)` (014) | returns the stored result |

Lock order is always: session row, then 013/014's locks, so these cannot deadlock with each
other or with answers outside a stored session. `lock_timeout` is 5 s; a timeout or any database
error is a `503` with nothing written (no in-memory fallback).

**Revision**: increases by one for each committed change (an answer, a skip, abandon, complete);
resuming does not change it. Answers and skips on different items commute, so they are never
refused for an older revision (offline retries keep working); discarding is the only operation
that needs the current revision.

Guarantees, shown by `backend/tests/test_pg_learning_continuity.py` against PostgreSQL 16 in CI: at
most one recorded answer, one XP award and one item update per attempt; one stored session per
start request; one completion per session; the same order of questions on every device.

## App behaviour

- Home and Practice show **Continue learning** for the server's active session ("2 of 6
  answered · 4 questions left"); the copy on this device only when the server cannot be reached.
- Opening it calls `resume` and shows the next unanswered item; a finished session shows its
  stored summary instead.
- After every answer the server's `next_position` decides what comes next.
- Offline: the answer stays on screen with **Try again**; the retry re-sends the same attempt id,
  so an answer that did reach the server is not counted twice. The copy on this device is kept
  until the server confirms completion.
- An answer for a session finished elsewhere shows that session's stored result.

## Limitations

- The app does not queue answers in the background: a failed answer waits on screen for **Try
  again** (no offline question generation).
- `/practice/start` still includes answers for older apps that do not send `include_answers=0`.
- The completion summary reads the session's answers from the last three days
  (`MAX_SESSION_AGE`); a session finished later than that is completed from the answers still in
  that window.
- Sessions started before this release have no stored row: they continue from the device copy, as
  before, and complete normally.
- Physical-device testing (Android/iOS) has not been done by the automated checks; "devices" in the
  tests are separate processes with no local state.

## Deployment order

Apply migrations 012, 013, 014, then 015 in the Supabase SQL Editor (each additive, safe to re-run),
then deploy the API. See `docs/DAILY_PLAN.md`, "Deployment order".
