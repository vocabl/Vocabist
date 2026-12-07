# Phase 7.1 final release handover

This document and the four Phase 7.1 reports come from the evidence at commit `4bc9f21`, the
last commit that changes anything outside `docs/`. The final commit adds only these
documents.

A commit cannot contain the results of CI runs on itself. After the final commit was pushed,
the APK and emulator workflows were run on it. Their run links, the rebuilt APK's SHA-256 and
the comparison with the checksum below are given in the delivery message.

| # | Item | Value |
|---|---|---|
| 1 | Final Git commit | the documentation commit after `4bc9f21` on `main` (hash in the delivery message). Source commit: `4bc9f21` |
| 2 | APK run (source commit) | [Android preview APK (arm64), run 47890138309](https://github.com/vocabl/Vocabist/actions/runs/47890138309): build and install jobs passed |
| 3 | Emulator run (source commit) | [Android emulator smoke test, run 47890138308](https://github.com/vocabl/Vocabist/actions/runs/47890138308): passed |
| 4 | APK download | the run page → **Artifacts** → `vocabist-preview-arm64`, or directly: `https://github.com/vocabl/Vocabist/actions/runs/47890138309/artifacts/16092980627`. The zip contains `vocabist-preview-arm64.apk` and `build-report.txt`. Downloading needs a GitHub account with read access to this repository. Artifacts are kept for 30 days; this one expires on 2027-01-06 |
| 5 | APK size | 51,098,388 bytes |
| 6 | SHA-256 | `2a3d6373686b86f4147f098a8b3ae17593460d36f51adaad63812d848a61dd96` |
| 7 | Package id | `com.vocabist.app`, versionName 1.0.0, versionCode 1 |
| 8 | Architecture | arm64-v8a only (`native-code: arm64-v8a`, `lib/arm64-v8a` only) |
| 9 | Build type and signing | release build. Signature verified by apksigner (v2 scheme) with the Expo prebuild **debug key** (`CN=Android Debug`, signer SHA-256 `fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c`). Installable by sideloading; not a Play Store release signature |
| 10 | API URL | `https://vocabist-api-staging.onrender.com`, found in the JS bundle. Release builds ignore any server override |
| 11 | Embedded commit | `4bc9f21`, found in the JS bundle. The build id is the last commit that changed anything outside `docs/`, so the documentation-only final commit embeds the same id |
| 12 | APK installation | on an x86_64 API 34 emulator whose image translates ARM code: the downloaded artifact's SHA-256 matched the build report, `adb install` returned `Success`, and Android registered the package as `primaryCpuAbi=arm64-v8a` |
| 13 | ARM64 launch | **not validated.** On that x86_64 image React Native's SoLoader looks for `lib/x86_64` and stops with `SoLoaderDSONotFoundError`. No ARM64 emulator or ARM64 phone was available, so the ARM64 APK has never been started |
| 14 | Emulator results | the x86_64 release builds of `4bc9f21` passed **28/28** phone-screen checks: 19 without providers, 2 with a simulated NVIDIA provider, 7 as admin. The signed-in restart check passed, with the process verified as terminated, the signed-in tab bar required and crash reports watched. 5/5 extra restart cycles passed, no crash report appeared, and the production-configuration launch smoke passed. Those builds also ran 82/82 API checks without providers and 17/17 with the simulated NVIDIA provider |
| 15 | Hermes crash | open; see below |
| 16 | Backend and frontend tests | see the test status section below |
| 17 | NVIDIA real provider | **not tested.** See below |
| 18 | Manual steps | see below |
| 19 | Production | **nothing deployed, no migration run, no content imported or published, no provider setting changed** |
| 20 | Working tree | clean when the final commit was pushed; confirmed in the delivery message |

## Permissions in the APK

The APK declares these permissions:

- ACCESS_NETWORK_STATE
- CAMERA (photo capture)
- FOREGROUND_SERVICE and FOREGROUND_SERVICE_MEDIA_PLAYBACK
- INTERNET
- MODIFY_AUDIO_SETTINGS
- READ_MEDIA_IMAGES
- RECORD_AUDIO (Speaking practice; requested only when the learner taps Record)
- USE_BIOMETRIC and USE_FINGERPRINT
- VIBRATE
- WAKE_LOCK
- two package-internal permissions:
  - `com.google.android.finsky.permission.BIND_GET_INSTALL_REFERRER_SERVICE`
  - `com.vocabist.app.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`

This is the same list as every Phase 7 and 7.1 build. READ_EXTERNAL_STORAGE,
WRITE_EXTERNAL_STORAGE and SYSTEM_ALERT_WINDOW are absent, and `verify-apk.sh` fails if they
appear.

The assets contain no secrets: no tunnel hosts, no private LAN addresses, no `nvapi-` keys
and no service-role strings.

## Reproducible build

Two builds of the same source used to produce different checksums. Two causes were found and
fixed:

1. React Native's Gradle plugin wrote the build machine's IP address into the resource
   `react_native_dev_server_ip`. `0c07a03` pins it to `localhost`.
2. The Android Gradle plugin adds a dependency-info block for the Play Console (signing-block
   id `0x504b4453`), encrypted with a fresh key on every build. `4bc9f21` leaves it out of
   this sideloaded APK.

`verify-apk.sh` now checks both. Every file inside the APKs was already identical; the
evidence is in `docs/PHASE_7_1_APK_BUILD.md`.

The rebuild of the final commit is the test of whether this worked. Its result is reported in
the delivery message, including any mismatch.

## Hermes crash incident (open)

| Field | Value |
|---|---|
| Where | Run 47869729247, commit `dc946a1`, end-to-end x86_64 release build on the API 34 emulator |
| What | a native crash inside `libhermesvm.so` (the JavaScript engine), about 0.3 s after React Native logged `Running "main"`, during a cold start after force-stop. The process died and the home screen showed. There was no Java exception and no ANR. The deepest captured frame was `hoost_make_fcontext`. The signal and top frames were not captured by the log filter used then |
| Frequency | 1 failure in the 4 cold starts of that build in that run. Earlier runs had 0 in 4 each |
| Since | 0 crashes in 24 cold starts: 8 each on `340cdc7`, `0c07a03` and `4bc9f21`, the 7 relaunches plus the first start of each run. All 5 extra restart cycles passed in each of those runs |
| Status | **not fixed.** No root cause has been identified and no fix was made. Not reproduced since. Seen only on the x86_64 emulator |
| Detection now | the UI driver reads Android's crash buffer after every relaunch. A crash fails the check and is saved as `smoke/crash-*.txt` with the signal and top frames, and the workflow fails on any native-crash marker |
| Recommended | repeated cold-start testing (force-stop and reopen, at least 20 times) on a physical ARM64 phone, keeping `adb logcat -b crash` output if it happens |

## Test status

These are the latest actual results. Each line names the commit the result comes from.
Backend code has not changed since `dc946a1`, and app code and tests since `340cdc7`.

| Check | Latest result | Commit |
|---|---|---|
| Backend tests (in process) | passed, 805 tests | `dc946a1` (Backend tests run 47869735392) |
| PostgreSQL integration tests | passed, 132 tests (+2 performance) | `dc946a1` |
| Real test-stack API tests (`e2e-api` job) | passed: 82/82 without providers, 17/17 with the simulated NVIDIA provider; provenance tool verified | `dc946a1` |
| Docker image smoke | passed | `dc946a1` |
| Frontend tests, TypeScript, ESLint, Expo dependency check | passed (187 frontend tests) | `dc946a1` (Frontend checks run 47869741835) |
| Secret scan | passed | every push, including `4bc9f21` |
| Dependency audit | passed | `985e68d`, the last run; no dependency changed since |
| Android ARM64 APK build and verification | passed | `4bc9f21` |
| Android emulator (x86_64 builds) | passed, 28/28 phone checks | `4bc9f21` |
| ARM64 launch | not tested (no ARM64 device or emulator) | — |
| Real NVIDIA, Azure, purchases, Google sign-in, email | not tested | — |

Skipped tests: none, apart from 2 performance tests deselected in the PostgreSQL job by
design. They run in their own step and passed.

After the final commit was pushed, the backend, frontend, dependency-audit, APK and emulator
workflows were run on it. Their results are in the delivery message.

## NVIDIA real-provider status

- **Not run against NVIDIA.**
  - The GitHub repository has no `NVIDIA_API_KEY` secret.
  - This sandbox has no external network.
  - The Render backend has neither the Phase 7.1 deployment nor migration 024.
- **What every "NVIDIA configured" result is.** It comes from a mocked HTTP endpoint (unit
  tests) or a local stand-in server (end-to-end tests). These are simulated-provider tests.
- **Rules-only checks** (duplicates, self-references, publish gate) ran on all 325 items, and
  all pass.
- **Content state.** All AI-drafted content is still in REVIEW; nothing was published.
- **How to run it for real:** `docs/NVIDIA_CONTENT_REVIEW_REPORT.md`.

## Outstanding manual steps

1. **Install the APK on a physical ARM64 Android phone.** Uninstall any copy signed with a
   different key first. Then:
   - Check the download: `sha256sum vocabist-preview-arm64.apk` must print the SHA-256 above.
   - Walk through the flows in `docs/PHASE_7_1_MOBILE_VALIDATION.md`.
   - Run the repeated cold-start test above.

   The APK talks to the production API, which does not have Phase 7.1 yet.
2. **Optional:** add the GitHub secret `NVIDIA_API_KEY`, then run Actions → "NVIDIA content
   pre-review (repository batches)".
3. **On a test or staging database first:**
   1. Back it up.
   2. Apply migrations 010–019 and 021–023 if missing, then 024.
   3. Deploy the API.
   4. Apply 020.
   5. Run `tools/correct_phase6_provenance.py` as a dry run, then with `--apply`.
   6. Import the batches.
   7. Pre-review them.
   8. Review and publish each item yourself.
4. **Decide on the seed words and articles** (completion report, section 7).
5. **For a Play Store release,** sign with a release key. This APK uses the debug key.
