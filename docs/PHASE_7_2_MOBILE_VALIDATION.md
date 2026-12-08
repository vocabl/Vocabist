# Phase 7.2 mobile validation

All mobile results come from GitHub Actions on an **x86_64 Android 14 (API 34) emulator**.
The x86_64 release builds were made from source commit `03dac05`, the last commit with code
or test changes. **Nothing was tested on a physical device.** The real-device screen
recording was not received (see `PHASE_7_2_UX_AUDIT.md`).

Emulator run: [Android emulator smoke test, run 47988489520](https://github.com/vocabl/Vocabist/actions/runs/47988489520),
which passed.

The stack is the same as in Phase 7.1:

- a throwaway PostgreSQL database with migrations 001–024
- PostgREST
- the real API (`DB_BACKEND=supabase`)
- test accounts that exist only in that database

No production data or real credentials were used.

## Results

| Test | Result |
|---|---|
| UI driver self-test (restart check, fake adb) | 5/5 passed |
| Production-configuration launch smoke | passed |
| API end to end, without providers | **101/101 passed** (82 from Phase 7.1 + 19 new) |
| Android UI, without providers | **24/24 passed** (19 + 5 new) |
| API end to end, simulated NVIDIA provider | 17/17 passed |
| Android UI, simulated NVIDIA provider | 2/2 passed |
| Android UI, admin | 7/7 passed |
| Phone-screen checks in total | **33/33 passed** |
| Extra terminate-and-relaunch cycles | 5/5 signed in, no crash report |

The backend workflow's `e2e-api` job on `03dac05` (run 47988489667) also passed 101/101 and
17/17.

## New Phase 7.2 checks

**API**, on the real stack:

- Each preference saves on its own and comes back from the server: country, interface
  language, explanation language, English variant, time zone, manual time zone mode, time
  format, date format, appearance, week start, learning goals, difficulty and daily goal.
- An invalid time zone is refused with 422 and nothing changes.
- All preferences survive sign-out and sign-in.
- Reminders stay off.
- Word lookup:
  - a published word is found with its lesson;
  - an unknown word answers "not found" in under 25 s;
  - a Phase 7 word still in REVIEW is never shown as a Vocabist lesson.

**Android UI:**

- Tapping a word in an article ends in a definition, "not found" or an error with Try again
  within 25 s. In the run it ended in "No definition found" after 2.6 s: the test stack has no
  dictionary access and no AI.
- The article stays open after the sheet is closed.
- Changing a preference (24-hour time) shows no save error.
- That preference is still selected after the app is force-stopped and reopened.
- The reminder switches are shown off and disabled.

## Coverage of the brief's list

| Area | Covered by | Not covered |
|---|---|---|
| New-user onboarding | API (register, onboarding); UI (welcome → onboarding opens) | the full onboarding form through the UI |
| Returning-user login | UI sign-in (learner and admin); API | — |
| Preference save and reload | API, every preference; UI, one preference across a restart | each preference through the UI; a real network drop on the device |
| Home, Discover, Saved, word details | UI | — |
| Audio | not measurable on the emulator (no audio check) | audio playback |
| Translation | API without NVIDIA (honest error) | real translation |
| Article reading and word lookup | UI and API | slow-network and timeout cases on the device (covered by unit tests only) |
| Practice, session recovery | API (scoring, XP once, resume from another sign-in); UI restart | answering questions through the UI |
| Sentence feedback | backend tests (no XP, no progress change) | UI |
| Profile | UI (admin redirect, sign-in state) | — |
| Offline and reconnect | frontend unit tests (startup and continuity) | real offline mode on the emulator |
| Font scaling, screen sizes, rotation | **not tested.** The emulator image is 320×640 at one font scale | all |

## Not validated

- A physical device.
- ARM64 launch.
- Real NVIDIA, Azure, purchases, Google sign-in and email.
- Visual polish against the recording.
- Different screen sizes and font scales.
