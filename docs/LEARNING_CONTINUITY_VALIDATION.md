# Learning continuity validation

Design: `docs/LEARNING_CONTINUITY.md` (migration 015). Results from GitHub Actions
(`test` and `postgres` jobs, run `47695180446`). "Device" in the PostgreSQL tests means a
separate process or connection with no local state; no physical phone was used.

| # | Situation | How it is covered | Result |
|---|---|---|---|
| 1 | Answer, then close the app | answer, XP and session position are committed in one transaction (`record_session_answer`); `GET /practice/sessions/active` returns the session with `next_position` (`test_active_get_resume_skip_and_completion`) | resumes at the next question |
| 2 | Force-stop | emulator smoke test force-stops and relaunches the app (`android-emulator-smoke.yml`); server state as in 1 | app restarts cleanly (see `docs/ANDROID_RELEASE_VALIDATION.md`) |
| 3 | Phone restart | same as 2 from the server's point of view (no state is kept only in memory on the device) | not run on a device |
| 4 | Log out and in again | sessions belong to the account, not the token; `active` is looked up by user id | covered by design; manual check listed |
| 5 | Reinstall | same as 4: nothing needed from the device | manual check listed |
| 6 | Another Android device | `test_pg_learning_continuity.py::test_android_then_ios_continue_at_the_next_question_and_finish_once` (two processes) | continues at the next question, completes once |
| 7 | Android then iOS | same test | same |
| 8 | Two devices answer the same question | `test_two_devices_answer_the_same_question_at_once`, `test_twenty_concurrent_copies_of_one_item` | recorded once, one XP award |
| 9 | Two devices resume the same session | `test_two_processes_answer_the_same_session`, `test_a_retried_start_returns_the_same_session` | one session, consistent position |
| 10 | Request times out after the answer was saved | retry with the same `attempt_id` returns the stored result (`test_answers_move_the_server_position_and_retries_are_idempotent`, `test_retry_on_another_instance_returns_the_original_result`) | `duplicate: true`, no second XP |
| 11 | Session completed while another device has an old copy | `test_active_get_resume_skip_and_completion` (late answer 409 "already finished", late skip 409) and the app's `closed` handling in `app/session.tsx` shows the stored result | nothing counted twice |
| 12 | Network lost during a session | the failed answer stays on screen for **Try again** with the same attempt id; nothing is recorded until the server confirms | no loss, no duplicate |
| 13 | Time zone changes mid-session | `test_time_zone_change_during_an_unfinished_session` (Kolkata -> London -> Los Angeles) | answers once, completion once, learning day unchanged |

Also verified: a stale device cannot discard a session (`abandon` needs the current
revision); database failures return 503 with no fallback write; injected failures and
lost connections inside an answer leave the session unchanged.

## Known limitations (unchanged, by design)

- **No background answer queue.** A failed answer waits on screen for *Try again*. A
  durable offline queue would need local question generation and conflict rules for
  answers recorded on another device in the meantime; adding it as a quick workaround
  would risk double counting, so it is left out.
- `/practice/start` still includes answers for older apps that do not send
  `include_answers=0` (current apps send it).
- The completion summary reads the session's answers from the last three days
  (`MAX_SESSION_AGE`).
- Sessions started before migration 015 resume from the device copy only.
