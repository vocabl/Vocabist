# Physical device test checklist (F-90)

The shipped Android APK is arm64-v8a only. CI builds and installs it, but the CI emulator is
x86_64, so the shipped binary has **never been launched**. The emulator smoke test runs a
separate x86_64 build of the same commit. This checklist is for the owner's phones. Fill in
the results table at the end and commit it (no personal data, no passwords).

Status: **pending**. No physical-device evidence exists yet.

## What you need

- An Android phone with a 64-bit ARM processor (any phone from the last six years) on an Android version
  Expo SDK 57 supports. Ideally a second phone from another manufacturer.
- For iOS: an iPhone with a development or TestFlight build. No iOS build exists in CI, so
  iOS needs its own build first.
- The APK from the latest green "Android preview APK (arm64)" run (artifact
  `vocabist-preview-arm64`). Check its SHA-256 against the run summary before installing.
- A test account that already has progress (to check restoration), and a new email for a new
  account.
- A computer with `adb` (optional, for logs): `adb logcat -b crash -d` after each crash.

Record for every run: phone model, Android version, Android System WebView version
(Settings → Apps → Android System WebView), APK commit and SHA-256, date, network (Wi-Fi or
mobile).

## 1. Installation and first launch

1. Uninstall any earlier Vocabist build. Install the APK ("Install unknown apps" for the file
   manager).
2. Open it. **Expect:** splash with the approved logo, then the welcome screen within about
   5 seconds on Wi-Fi. No "App keeps stopping".
3. Force-close it (Settings → Apps → Vocabist → Force stop) and open it again 3 times.
   **Expect:** it opens each time. This covers F-80 (Hermes) and F-110 (WebView) on ARM.

## 2. Accounts and sessions

1. Sign in with the existing account. **Expect:** Home with the learner's own numbers.
2. Force-close and reopen. **Expect:** still signed in, no login screen.
3. Turn on airplane mode, force-close, reopen. **Expect:** "No connection" with Retry; the
   account is not signed out. Turn the network on and tap Retry.
4. Leave the app in the background for more than 5 minutes, return. **Expect:** no sign-out.
5. Sign out, then create a new account. **Expect:** onboarding, and none of the first
   account's words or numbers appear anywhere.
6. Optional: sign in on a second phone and reset the password from the first. **Expect:** the
   second phone signs out at its next request (Phase 9 change).

## 3. Home and navigation

1. Switch between all tabs 10 times. **Expect:** no blank screens or long spinners; the
   screen starts at the top after a tab change.
2. Rotate the phone if it allows rotation, and use system font size "Largest". **Expect:** no
   cut-off buttons.

## 4. Learning

1. Start today's session, answer 10 questions. Turn on airplane mode before one answer and
   tap Submit. **Expect:** "not saved" message; after the network is back, Submit records it
   once (check that Home counts it once).
2. Finish the session. **Expect:** summary within a few seconds; Home "Today so far" includes
   the session. Words practised counts each word once per day.
3. Smart Review and a Learning Path: open, answer a few, leave and continue.

## 5. Reading and lookup

1. Open an article, tap 5 words. **Expect:** meaning in this sentence; save one.
2. Leave the article halfway, force-close, reopen it. **Expect:** "Continue reading" returns
   to the same place.
3. Answer the comprehension questions. **Expect:** completion counted once.
4. Search for a word in Discover, including text with commas or brackets
   (`well, (then)`). **Expect:** results or "no results", never an error.

## 6. Audio and microphone

1. Word page: Listen, US, UK, Slow. **Expect:** sound plays; the label names what played;
   Slow is slower with the voice at the same pitch (not deeper).
2. Listening practice: hear a word and a sentence; "Play it slower".
3. Silent switch or Do Not Disturb on (iPhone ring/silent switch): audio still plays.
4. Speaking Studio without Azure: "Listen & Repeat", **no** microphone prompt, no Record.
5. With Azure configured (F-51): Record, then **Deny** the permission. **Expect:** "Try
   again" and "Open settings". Allow it in Settings and return. **Expect:** Record works.
6. Record, then press Home during recording. **Expect:** on return "Recording stopped
   because you left the app. Nothing was sent."
7. Record and check. **Expect:** scores only from the service; Play my recording; Hear it.
8. Double-tap Record quickly. **Expect:** one recording.

## 6a. Appearance and profile photo (Phase 9 addendum)

1. Settings → Appearance → Dark. **Expect:** every tab, a practice session, a word page, an
   article with the word sheet, Speaking, Settings and a toast are dark navy with readable text;
   the status bar icons are light. The welcome screen stays ivory with the unchanged logo.
2. Choose System; switch the phone between light and dark while the app is open. **Expect:** the
   app follows at once. Force-close and reopen: the choice is kept. Sign out: it is still kept.
3. Profile → tap the avatar → Choose a photo. Crop it in the editor; check the preview; Save.
   **Expect:** the photo on Profile, Home and Account. Repeat with Take a photo (camera).
4. Start saving with airplane mode on: "You're offline…" and Try again works once online.
   Cancel during "Preparing" and "Saving".
5. Remove photo. **Expect:** initials everywhere. Sign in as another account: the first
   account's photo is never shown.
   Before migration 025 is applied, Save answers "Profile photos are not available yet".

## 7. Stability and memory

1. A 20-minute session of mixed practice with audio. **Expect:** no slowdown or crash.
   Optional: `adb shell dumpsys meminfo com.vocabist.app` at the start and the end; note the
   "TOTAL PSS" values.
2. Battery: no unusual drain in Settings → Battery after an hour in the background.

## 8. After a crash

Run `adb logcat -b crash -d > crash.txt` and `adb bugreport` if possible. Note the steps. Do
not share files that contain account emails.

## Results

| Date | Phone / Android / WebView | APK commit / SHA-256 | Sections passed | Problems |
|---|---|---|---|---|
| | | | | |
