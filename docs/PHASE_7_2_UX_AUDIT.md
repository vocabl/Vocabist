# Phase 7.2 UX audit

## The screen recording was not received

The brief refers to an attached real-device screen recording (about 4 min 40 s). It never
reached this environment: no video file was in the session, the workspace, or anywhere on the
sandbox disk (searched for `.mp4`, `.mov`, `.webm`, `.mkv` and `.3gp`).

Because of that:

- this audit is **code-based**. It starts from the symptoms described in the brief: the
  repeated "Couldn't save. Check your connection and try again." near the country/language
  and time zone settings, a word-lookup sheet stuck loading, duplicated language controls,
  reminder switches that look functional, and settings described as "for a future update";
- nothing visual was changed on the strength of assumptions about the video. Home layout
  and spacing were reviewed in code but **not redesigned** (see H-1);
- every finding below names the code that causes it and, where one exists, the automated test
  that reproduces it.

## Findings registry

Severity: **P0** blocks a core task or misleads the learner about their data; **P1** is a
visible defect or inconsistency; **P2** is polish.

| ID | Sev. | Screen | Evidence | Cause | Fix (status) |
|---|---|---|---|---|---|
| P-1 | P0 | Preferences | Brief: repeated "Couldn't save…" | **Most likely: the production API does not have `PATCH /preferences`.** Every backend commit since `79706a4` (2026-12-06) carries `[skip render]`, and Render deploys `main` only on commits without it. `/preferences` was added in `30ceee3` (`[skip render]`), after `79706a4`. An API without the route answers **404**, which the app reported as a connection problem. This sandbox has no network access to Render, so the deployed version could not be checked directly | **Blocker: deploy the API** (not allowed in this phase). App side: a 404/405 now says "the Vocabist server doesn't support this setting yet" (fixed) |
| P-2 | P0 | Preferences | `PreferencesProvider.update` | A change was shown and **stored on the device before the server answered**, and was **kept after a failure**. The screen showed a value the server never saved, and the next launch still showed it | Failed changes roll back to the last server-confirmed value (fixed; `tests/phase72.test.mjs`) |
| P-3 | P0 | Preferences | same | No ordering: two quick changes could finish out of order, and the older answer overwrote the newer choice | Per-field request ids. Older answers never overwrite newer choices; an older failure never undoes a newer change (fixed; tested) |
| P-4 | P1 | Preferences | `preferences.tsx` `save()` | Every failure said "Check your connection", including invalid values, an expired session and server errors | Messages per cause (offline, timeout, outdated server, invalid value, signed out, server error) and an inline **Try again** that resends the same change (fixed; tested) |
| P-5 | P1 | Region setup | `setup-confirm` | "Confirm" closed the screen even when saving failed | Closes only after the server confirms (fixed) |
| L-1 | P0 | Reading | `read/[id].tsx`, `GET /lookup` | Possible endless spinner. The server's AI fallback (`ai_define`) used the gateway chain without a limit (up to three models with retries, minutes). The app waited 30 s, then a **failure was shown as "No definition found"** | The server bounds the AI fallback to 12 s. The app waits 20 s and then shows an error with **Try again**; "not found" is shown only when the server says so (fixed; tested) |
| L-2 | P1 | Reading | same | Repeated taps on several words: a late answer could fill the sheet with the wrong word. Closing the sheet or leaving the screen during a request still applied the result | Only the latest tap updates the sheet; closing or leaving ignores late answers; a second tap on the loading word is ignored; results are cached for the visit (fixed) |
| L-3 | P0 | Reading | `GET /lookup` | **Returned any word in the library, including REVIEW / AI-drafted entries.** Imported Phase 7 batches would have reached learners before review | Only PUBLISHED words come from the library; others fall through to the dictionary (fixed; unit test plus e2e: "address", a Phase 7 REVIEW word, is never shown as a Vocabist lesson) |
| L-4 | P1 | Reading | `ai_define` | The AI fallback asked for and showed an **IPA pronunciation**, which cannot be verified | No pronunciation is requested or shown from AI. Definitions say where they came from: "From a free online dictionary" or "Machine-written definition" (fixed; tested) |
| G-1 | P1 | Profile, word page | `profile.tsx`, `TranslatePanel.tsx` | **Two language settings for one thing.** The account had "Explain meanings in" (server), and Profile had a device-only "Translation language" (`vocabist.translationLanguage`) that the word page used. They could disagree | One setting: Profile shows "Explain meanings in" (server) and links to Preferences. The word page's "Show in your language" reads and changes the same preference. The old device value is only read, as a fallback, and is never written again (fixed; tested) |
| G-2 | P1 | Profile pronunciation | `applySideEffects` | Every preferences load set the audio accent from the English variant, **overwriting the learner's own pronunciation choice** on each launch | The accent follows the English variant only when the learner *changes* the variant. Pronunciation is labelled as a separate device setting (fixed) |
| G-3 | P2 | Preferences | labels | It was not clear that "Explain meanings in" also drives word-page translation, or that pronunciation audio is set elsewhere | Hints added (fixed; en, es, fr, de) |
| R-1 | P1 | Preferences, onboarding | switches | Reminder switches looked functional, saved "on" states, and onboarding had a whole reminders step, although no reminders exist | Preferences: switches shown off and disabled, labelled "Coming in a later update", with a note that no permission will be asked. Onboarding: reminders step removed. Older drafts never store reminders as on (fixed; tested) |
| D-1 | P2 | Preferences | appearance, week start, difficulty | Already labelled "saved for a later update" (verified). Time format and date format do apply (`fmt`) | No change needed. Dark mode is not implemented and was not attempted |
| W-1 | P2 | Word page, sentence feedback | `UseItPanel.tsx` | The structured feedback view had no "can be wrong" note. A timeout said "offline" | AI caveat added. Timeouts are reported as timeouts. Writing a sentence still never changes progress or XP (unchanged; backend test) |
| H-1 | — | Home | `home.tsx` | Reviewed in code: the daily plan is first, then continue learning, reviews, recommendation, path, reading, explore. Spacing and order could not be judged without the recording | **Not changed** (no evidence) |
| K-1 | — | Word page | `KeyboardAwareScrollView`, sticky bar hidden while the keyboard is open | Already handled in code | Unchanged; covered by the emulator run |

## Separation

| Group | Items |
|---|---|
| Confirmed defects (fixed) | P-2, P-3, P-4, P-5, L-1, L-2, L-3, L-4, G-1, G-2, R-1, W-1 |
| Improvements | G-3, the lookup source notes |
| Backend deployment blockers | **P-1**: the production API probably lacks `/preferences` (and everything else added since `79706a4`). The app-side fixes make the failure honest; only a deploy makes saving work |
| Not implemented (presented honestly) | reminders, dark appearance, week start, difficulty |
| Not done | video-based visual review, Home layout changes, physical-device testing |
