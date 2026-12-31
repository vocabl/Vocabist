#!/usr/bin/env bash
# Opt-in release upload-key signing injector for Expo-generated Android projects.
# Does NOT run during preview builds (android-apk.yml stays debug-signed preview).
#
# Fails closed unless all four environment variables are present and the keystore
# file exists. Never falls back to debug signing and never prints secret values.
set -euo pipefail

G="${1:-frontend/android/app/build.gradle}"
[ -f "$G" ] || { echo "build.gradle not found: $G" >&2; exit 1; }

for var in \
  ANDROID_UPLOAD_KEYSTORE_PATH \
  ANDROID_UPLOAD_STORE_PASSWORD \
  ANDROID_UPLOAD_KEY_ALIAS \
  ANDROID_UPLOAD_KEY_PASSWORD; do
  if [ -z "${!var:-}" ]; then
    echo "missing required signing environment variable: $var" >&2
    exit 1
  fi
done

if [ ! -f "$ANDROID_UPLOAD_KEYSTORE_PATH" ]; then
  echo "keystore file not found at ANDROID_UPLOAD_KEYSTORE_PATH" >&2
  exit 1
fi

grep -q "vocabist-release-signing" "$G" && { echo "release signing already configured"; exit 0; }

# Guard against silently keeping signingConfig signingConfigs.debug on release builds.
python3 - "$G" <<'PY'
import pathlib, re, sys

path = pathlib.Path(sys.argv[1])
text = path.read_text(encoding="utf-8")

release_block = """
// vocabist-release-signing (added by .github/scripts/android-release-signing.sh)
android {
    signingConfigs {
        release {
            def ksPath = System.getenv("ANDROID_UPLOAD_KEYSTORE_PATH")
            def ksPass = System.getenv("ANDROID_UPLOAD_STORE_PASSWORD")
            def keyAliasEnv = System.getenv("ANDROID_UPLOAD_KEY_ALIAS")
            def keyPass = System.getenv("ANDROID_UPLOAD_KEY_PASSWORD")
            if (!ksPath || !ksPass || !keyAliasEnv || !keyPass) {
                throw new GradleException("Release signing requires all ANDROID_UPLOAD_* environment variables.")
            }
            storeFile file(ksPath)
            storePassword ksPass
            keyAlias keyAliasEnv
            keyPassword keyPass
        }
    }
    buildTypes {
        release {
            signingConfig signingConfigs.release
        }
    }
}
"""

# Replace any pre-existing release debug signingConfig reference inside buildTypes.release
updated = re.sub(
    r"(release\s*\{[^}]*?)signingConfig\s+signingConfigs\.debug",
    r"\1signingConfig signingConfigs.release",
    text,
    count=1,
    flags=re.DOTALL,
)
path.write_text(updated + release_block, encoding="utf-8")
PY

echo "configured opt-in release upload signing in $G (credentials read from env only)"
