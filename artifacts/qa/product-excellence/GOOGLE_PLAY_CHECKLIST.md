# Google Play Store Release Readiness Checklist

| # | Play Store Requirement | Current Technical / Repo State | Status | Exact Action Required |
| --- | --- | --- | --- | --- |
| 1 | **Package / Application ID** | `com.vocabist.app` locked in `frontend/app.json` and verified in APK manifest | `PASS` | Lock forever once created in Play Console |
| 2 | **Versioning (`versionName` / `versionCode`)** | `version: "1.1.0"`, `android.versionCode: 2` | `PASS` | Increment `versionCode` monotonically on every Play upload |
| 3 | **Target SDK level** | Built APK `target_sdk_version=36` (exceeds Google Play current API 35/34 minimum) | `PASS` | Verified in CI emulator logcat |
| 4 | **Android App Bundle (`.aab`)** | Preview workflow produces arm64 `.apk`; `.aab` workflow open in PR #39 | `BLOCKED` | Harden & merge PR #39, configure `vocabist-play-release` secrets, run manual `.aab` build |
| 5 | **Play App Signing & Upload Key** | Debug key only (`CN=Android Debug`); no upload keystore uploaded | `BLOCKED` | Owner creates Play Console app, enrolls Play App Signing, uploads keystore secrets to GitHub |
| 6 | **Android Permissions & Disclosures** | Compiled APK declares `INTERNET`, `ACCESS_NETWORK_STATE`, `CAMERA`, `RECORD_AUDIO`, `READ_MEDIA_IMAGES`, `MODIFY_AUDIO_SETTINGS`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MEDIA_PLAYBACK`, `USE_BIOMETRIC`, `USE_FINGERPRINT`, `VIBRATE`, `WAKE_LOCK` | `PARTIAL` | Declare `CAMERA` / `READ_MEDIA_IMAGES` (Visual Capture & Avatar) and `RECORD_AUDIO` (Listen & Repeat) in Play Console; verify `FOREGROUND_SERVICE_MEDIA_PLAYBACK` / `USE_BIOMETRIC` necessity before Play review (or strip unused Expo permissions in `app.json` if not required at runtime) |
| 7 | **Account Deletion Requirement** | In-app account deletion route exists (`POST /account/delete` / Profile -> Account) | `PARTIAL` | Publish a public **web account-deletion URL** + in-app verification matching Google Play Account Deletion policy (required alongside `docs/STORE_AND_PRIVACY.md`) |
| 8 | **Privacy Policy & Data Safety** | Store/privacy matrix drafted in `docs/STORE_AND_PRIVACY.md`; `vocabist.app` placeholder URLs in docs | `BLOCKED` | Publish live HTTPS Privacy Policy URL, verify Data Safety form matches Supabase auth/learning/Sentry/AI disclosures, add URL to Play Console |
| 9 | **Play Console App & Content Rating** | Not created/accessible from repo | `BLOCKED` | Register `com.vocabist.app` in Play Console and complete IARC content rating questionnaire |
| 10 | **Store Listing Assets (Icon, Feature Graphic, Screenshots)** | `512x512` `icon.png` + adaptive icon + splash exist and verified by `brand.test.mjs`; PR #41/#43 galleries captured UI | `PARTIAL` | Export 1024x500 Feature Graphic + final phone/tablet Play Store screenshots of current Playful Intelligence UI |
| 11 | **Testing Tracks & Closed/Internal QA** | Emulator CI passes `47/47`; physical-device QA pending | `BLOCKED` | Sideload preview APK on physical device, then promote signed `.aab` to **Internal testing** track before Closed/Production review |
| 12 | **Release Notes** | Summary notes ready in repo docs/PRs | `PARTIAL` | Draft user-facing v1.1.0 Play Console release notes |
