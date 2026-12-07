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

Built by [Android preview APK (arm64), run 47882767572](https://github.com/vocabl/Vocabist/actions/runs/47882767572)
from commit `0c07a03`. That is the last commit that changes anything outside `docs/`; every
later commit adds only reports.

| Field | Value |
|---|---|
| Artifact | `vocabist-preview-arm64` (artifact id 16088729033): `vocabist-preview-arm64.apk` + `build-report.txt`, available until 2027-01-06 |
| File size | 51,110,932 bytes |
| SHA-256 | `1de5dda00d227a768a002ce2682ef3a2633af82c822ddbeefb035d34e5542b84` |
| Package | `com.vocabist.app`, versionName 1.0.0, versionCode 1 |
| Architecture | arm64-v8a only (`native-code` and `lib/` both arm64-v8a) |
| Build type | release; signature verified by apksigner; signed with the Expo prebuild debug key (signer SHA-256 `fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c`). Not a Play Store signature |
| API URL | `https://vocabist-api-staging.onrender.com`, found in the JS bundle |
| Embedded build id | `0c07a03`, found in the JS bundle |
| Reproducible | the `react_native_dev_server_ip` resource is pinned to `localhost` (see below) |
| Secrets | none: no tunnel hosts, private LAN addresses, `nvapi-` keys or service-role strings in the assets |
| Permissions | ACCESS_NETWORK_STATE, CAMERA, FOREGROUND_SERVICE, FOREGROUND_SERVICE_MEDIA_PLAYBACK, INTERNET, MODIFY_AUDIO_SETTINGS, READ_MEDIA_IMAGES, RECORD_AUDIO, USE_BIOMETRIC, USE_FINGERPRINT, VIBRATE, WAKE_LOCK, plus two package-internal ones. READ/WRITE_EXTERNAL_STORAGE and SYSTEM_ALERT_WINDOW are absent |
| Install check | the downloaded artifact's SHA-256 matched the build report; `adb install` returned `Success`; Android registered `primaryCpuAbi=arm64-v8a` |
| Launch | **not validated on ARM64.** See the limitation below |

The install job's first attempt failed before the APK was touched: the emulator download was
corrupt ("Error on ZipFile unknown archive"). The job was re-run as attempt 2, which passed.
The same infrastructure error had also hit the previous build's install job.

### Reproducible builds

The build id is the last commit that changed anything outside `docs/`. A commit that only
adds reports therefore builds from the same source and embeds the same id.

The first two builds of identical source (`340cdc7` and the docs-only `722f717`) still
differed, in one resource string only: React Native's Gradle plugin writes the build
machine's IP address into `react_native_dev_server_ip` (`10.1.1.0` vs `10.0.140.37`). Every
other file in the two APKs was identical.

`0c07a03` pins that value to `localhost` (`.github/scripts/android-reproducible.sh`, run
after `expo prebuild`), and `verify-apk.sh` now fails if it holds anything else. The
completion report records whether the APK rebuilt at the final reports commit has the
same SHA-256.

To download it, open the run link → Artifacts → `vocabist-preview-arm64`.

To check the download, run `sha256sum vocabist-preview-arm64.apk`. The result must be
`1de5dda0…5542b84`.

To install it, copy the APK to an arm64 Android phone and allow installing from that source.
Uninstall any copy signed with a different key first.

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
**The arm64 APK itself has not been started on any device.** No arm64 emulator or arm64
phone was available. GitHub's hosted Linux runners are x86_64, and the ARM64 emulator images
need ARM hardware with virtualization.

## Building it yourself

The build needs no secrets. Either trigger it from the GitHub web interface (Actions →
"Android preview APK (arm64)" → Run workflow), or use the API:

    gh api -X POST repos/vocabl/Vocabist/actions/workflows/android-apk.yml/dispatches -f ref=main

To build locally, with Node 22, JDK 17 and the Android SDK:

    cd frontend && npm ci && npx expo prebuild --platform android --no-install
    cd android && ./gradlew assembleRelease -PreactNativeArchitectures=arm64-v8a
    ../../.github/scripts/verify-apk.sh app/build/outputs/apk/release/app-release.apk report.txt
