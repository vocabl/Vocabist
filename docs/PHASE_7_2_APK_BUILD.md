# Phase 7.2 APK build

The APK is built by the same pipeline as Phase 7.1 (`.github/workflows/android-apk.yml`). The
build is reproducible: the build-machine IP resource is pinned and there is no per-build
dependency-info block. The build id is the last commit that changed anything outside `docs/`.

## Build from source commit `03dac05`

The build is [Android preview APK (arm64), run 47988489609](https://github.com/vocabl/Vocabist/actions/runs/47988489609);
the build and install jobs passed.

| Field | Value |
|---|---|
| Artifact | `vocabist-preview-arm64` (artifact id 16136707047): `https://github.com/vocabl/Vocabist/actions/runs/47988489609/artifacts/16136707047`. Downloading needs a GitHub account with read access to the repository. Kept for 30 days, until 2027-01-07 |
| File size | 51,109,444 bytes |
| SHA-256 | `33ab82965f3fd8fd9f53480ac11b5ef6ec8374a61920711d2e8f34f1ed430138` |
| Package | `com.vocabist.app`, 1.0.0 (versionCode 1) |
| Architecture | arm64-v8a only |
| Build type and signing | release; signature verified (v2) with the Expo prebuild **debug key** (signer SHA-256 `fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c`). Can be sideloaded; not a Play Store signature |
| API URL | `https://vocabist-api-staging.onrender.com` |
| Embedded commit | `03dac05` |
| Permissions | unchanged from Phase 7.1: CAMERA and RECORD_AUDIO present; READ/WRITE_EXTERNAL_STORAGE and SYSTEM_ALERT_WINDOW absent |
| Secrets | none (no tunnel hosts, LAN addresses, key-like or service-role strings) |
| Reproducibility checks | dev-server IP `localhost`; dependency-info block absent |
| Install | on the x86_64 emulator: `Success`, registered as `primaryCpuAbi=arm64-v8a` |
| ARM64 launch | **not validated.** The x86_64 image cannot start an arm64-only React Native APK (`SoLoaderDSONotFoundError`), and no ARM64 device was available |

The documentation commit after `03dac05` changes only `docs/`, so it builds the same source.
The rebuild at that commit and its checksum comparison are in the delivery message.

## Important: this APK talks to the production API

The production API on Render is behind `main`: no backend commit since `79706a4` has
triggered a deploy. The Phase 7.2 preference fixes therefore make a failed save **honest**,
but they cannot make it **succeed** against that server. Until the API is deployed, a
preference change in this APK will say:

> Not saved: the Vocabist server doesn't support this setting yet.

That is if the server really lacks the route (this could not be checked from the sandbox).
The previous choice stays.
