# Android Production Signing Audit

## 1. Current Preview APK vs. Play Store Release Reality

Inspected `main` artifact `vocabist-preview-arm64.apk` (`android-apk.yml` run `52913826906`):
- **Artifact type:** `dist/vocabist-preview-arm64.apk` (`52,480,824` bytes, `arm64-v8a`, `com.vocabist.app`, `versionName 1.1.0`, `versionCode 2`).
- **Signing certificate verified:** `CN=Android Debug, OU=Android, O=Unknown, L=Unknown, ST=Unknown, C=US` (`v2` signature verified; SHA-256 `fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c`).
- **Conclusion:** Current `main` builds a **debug-signed sideloadable preview APK**, **NOT** a Google Play upload-key signed Android App Bundle (`.aab`).

## 2. Reconciled Status of Open PR #39 (`feat/android-release-signing-prep`)

Inspected open **PR #39** (`head: 0c9e506ce1367d91d9e35eac24cc9fb73640c7d3`, *`ci(android): opt-in signed release AAB workflow (Google Play App Signing)`*):
- **Files proposed in PR #39:**
  1. `.github/scripts/android-release-signing.sh` (fails closed unless all four `ANDROID_UPLOAD_*` env vars exist and keystore file exists; replaces any `signingConfigs.debug` reference in `buildTypes.release` with `signingConfigs.release`; prints no secret values).
  2. `.github/workflows/android-release-aab.yml` (`workflow_dispatch` only, explicit `confirm == "build-signed-release-aab"`, requires protected GitHub environment `vocabist-play-release`, writes keystore to `$RUNNER_TEMP/vocabist-upload.keystore` with `umask 077` & `chmod 600`, verifies `.aab` via `jarsigner -verify` and explicitly rejects `CN=Android Debug`, deletes temp keystore in `if: always()`).
- **Reconciliation & Gaps Identified Against Merged `main` (`a11c580`):**
  - **Conflict risk:** PR #39 does **not** conflict with any file touched in `main` or `feat/product-excellence-release-readiness` (`android-apk.yml` remains separate for preview APKs). Rather than duplicating PR #39 here, PR #39 can be reviewed/merged cleanly on its own — **with three small hardened follow-ups recommended before running it for Play Console:**
    1. Set `EXPO_PUBLIC_API_URL: https://vocabist-api-staging.onrender.com` explicitly (and ensure `EXPO_PUBLIC_ALLOW_SERVER_OVERRIDE` is unset) in the `Build signed release AAB` / `Generate native Android project` steps to match `android-apk.yml` (`main`) explicitly.
    2. Upgrade `npm run test:startup` in `android-release-aab.yml` to run the full `npm test` + `npm run lint` + `npx expo install --check` before building the Play release bundle, and verify `api_url` / `gwp_asan` in the `.aab` report just like `android-apk.yml` does.
    3. Pin GitHub Action versions in `android-release-aab.yml` (`actions/checkout`, `setup-node`, `setup-java`, `setup-gradle`, `upload-artifact`) to full commit SHAs (matching `android-apk.yml` and `frontend-checks.yml` on `main`).

## 3. Signing Enrollment Status (`BLOCKED` on Owner Action)

- **Upload keystore in repo / GitHub Secrets:** **Not present / unverified** (requires owner creation/storage in protected `vocabist-play-release` environment — never committed to Git).
- **Google Play App Signing enrollment:** **NOT CONFIGURED / UNVERIFIED** in this environment (`android-release-aab.yml` is unmerged in PR #39 and owner has not yet enrolled the upload key certificate in Google Play Console).
- Preparing a signing workflow in PR #39 does **not** mean Play Store signing is live or enrolled.

## 4. Exact Owner Procedure to Enable Production Signing

1. Generate a private upload keystore locally on an offline/trusted machine using `keytool -genkeypair -v -keystore vocabist-upload.keystore -alias vocabist-upload -keyalg RSA -keysize 2048 -validity 10000` (and export the public `.pem` certificate for Play Console if using separate Play App Signing upload key). Keep the keystore and passwords in an organizational password manager, never in git or chat.
2. Create GitHub Environment **`vocabist-play-release`** with required reviewer protection on `vocabl/Vocabist`.
3. Store four environment secrets in `vocabist-play-release`:
   - `ANDROID_UPLOAD_KEYSTORE_BASE64` (`base64 -w0 vocabist-upload.keystore`)
   - `ANDROID_UPLOAD_STORE_PASSWORD`
   - `ANDROID_UPLOAD_KEY_ALIAS` (`vocabist-upload`)
   - `ANDROID_UPLOAD_KEY_PASSWORD`
4. Review, harden (env `EXPO_PUBLIC_API_URL` + SHA pins), and merge **PR #39**, then manually trigger `Android signed release AAB` with input `build-signed-release-aab`, download `vocabist-release.aab`, and upload it to Google Play **Internal testing** first.
