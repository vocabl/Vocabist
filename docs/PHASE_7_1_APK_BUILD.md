# Phase 7.1 APK build

## How it is built

The APK is built by the existing pipeline, `.github/workflows/android-apk.yml`, on a
GitHub-hosted runner. It does not use EAS and needs no Expo account or secrets.

1. `npm ci`, then the startup tests and TypeScript.
2. `npx expo prebuild --platform android`. The native project is generated from `app.json`.
3. `./gradlew assembleRelease -PreactNativeArchitectures=arm64-v8a`.
4. `.github/scripts/verify-apk.sh` checks the result:
   - archive integrity
   - package, version and versionCode match `app.json`
   - native code is arm64-v8a only
   - the required permissions are present (`RECORD_AUDIO`, `CAMERA`) and the blocked ones
     are absent
   - the apksigner signature verifies
   - the production API URL and this commit's build id are in the JS bundle
   - startup strings and routes are present
   - no tunnel hosts, LAN addresses or key-like strings are embedded
5. A second job, **install**, downloads the artifact and checks its SHA-256 against the build
   report. It then installs the APK on an x86_64 API 34 emulator whose image translates ARM
   code, and checks that Android registers it as an arm64-v8a package
   (`.github/scripts/apk-install-check.sh`).

Nothing about the build changed in Phase 7.1:

| Item | Value |
|---|---|
| Application id | `com.vocabist.app` |
| Version | 1.0.0 (versionCode 1) |
| Architecture | arm64-v8a only |
| Build type | release, signed with the Expo prebuild **debug key**. Installable, but not a Play Store signature |
| API | `https://vocabist-api-staging.onrender.com`. Release builds ignore any override |
| Secrets | none embedded |

The APK is never committed. It is a workflow artifact named `vocabist-preview-arm64`,
containing the APK and `build-report.txt`, kept for 30 days.

## Delivered APK

The APK for the final Phase 7.1 commit is produced by the "Android preview APK (arm64)" run
on that commit. The commit hash, run link, file size and SHA-256 are listed in the final
delivery message and in that run's summary. The SHA-256 is not written into this file: the
bundle contains the commit id, so committing the checksum would change the commit and
therefore the APK.

To download it, open GitHub → Actions → "Android preview APK (arm64)" → the run for the final
commit → Artifacts → `vocabist-preview-arm64`. The zip contains
`vocabist-preview-arm64.apk` and `build-report.txt`.

To install it, copy the APK to an arm64 Android phone and allow installing from that source.
Because the signature is a debug key, uninstall any copy signed with a different key first.

To check the download, run `sha256sum vocabist-preview-arm64.apk` and compare the result with
`sha256:` in `build-report.txt`.

## Reference build before the final commit (`985e68d`, run 47861001065)

| Field | Value |
|---|---|
| size | 51,110,700 bytes |
| sha256 | `66ecb9b3af377c95aaaf3b3d2a6be6fb41b40eda87653eb614d228d5292dbad3` |
| native code | arm64-v8a |
| permissions | ACCESS_NETWORK_STATE, CAMERA, FOREGROUND_SERVICE, FOREGROUND_SERVICE_MEDIA_PLAYBACK, INTERNET, MODIFY_AUDIO_SETTINGS, READ_MEDIA_IMAGES, RECORD_AUDIO, USE_BIOMETRIC, USE_FINGERPRINT, VIBRATE, WAKE_LOCK, plus two package-internal permissions |
| signing | debug key (verified) |
| api_url | `https://vocabist-api-staging.onrender.com`, found in the bundle |
| build_id | `985e68d`, found in the bundle |
| install on the emulator | `Success`, `primaryCpuAbi=arm64-v8a` |

## The emulator launch limitation

The x86_64 emulator image reports the ABIs `x86_64,arm64-v8a` and installs the arm64 APK.
Starting it there fails with
`SoLoaderDSONotFoundError: couldn't find DSO to load: libreactnative.so`.

React Native's SoLoader looks for native libraries under the device's *primary* ABI, which is
`lib/x86_64` inside the APK. This APK contains only `lib/arm64-v8a`. A real arm64 phone has
arm64-v8a as its primary ABI, so this mismatch does not occur there.

The install job records this failure as a known limitation. Any other launch failure fails
the job.

Launch and the authenticated flows are tested instead with x86_64 release builds of the same
commit (`android-emulator-smoke.yml`, see `docs/PHASE_7_1_MOBILE_VALIDATION.md`).
**The arm64 APK itself has not been started on any device.**

## Building it yourself

The build needs no secrets. Either trigger it from the GitHub web interface (Actions →
"Android preview APK (arm64)" → Run workflow), or use the API:

    gh api -X POST repos/vocabl/Vocabist/actions/workflows/android-apk.yml/dispatches -f ref=main

To build locally, with Node 22, JDK 17 and the Android SDK:

    cd frontend && npm ci && npx expo prebuild --platform android --no-install
    cd android && ./gradlew assembleRelease -PreactNativeArchitectures=arm64-v8a
    ../../.github/scripts/verify-apk.sh app/build/outputs/apk/release/app-release.apk report.txt
