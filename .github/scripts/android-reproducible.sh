#!/usr/bin/env bash
# Make the generated Android project build the same APK on every runner.
# React Native's Gradle plugin writes the build machine's IP address into the resource
# string react_native_dev_server_ip (used only by the development server in debug). On CI
# that address changes per runner, so two builds of the same source differed only in
# resources.arsc (observed: 10.1.1.0 vs 10.0.140.37). Pin it to "localhost".
# AGP also adds an encrypted "dependency info" block (for the Play Console) to the APK
# signing block, encrypted with a fresh key on every build, so the file checksum changed
# even when every file inside was identical. Leave it out of this sideloaded preview APK.
# Run after `expo prebuild` (android/ is generated, not committed).
set -euo pipefail
G="${1:-frontend/android/app/build.gradle}"
grep -q "vocabist-reproducible-build" "$G" && { echo "already applied"; exit 0; }
cat >> "$G" <<'GRADLE'

// vocabist-reproducible-build (added by .github/scripts/android-reproducible.sh)
android {
    dependenciesInfo {
        includeInApk = false
        includeInBundle = false
    }
}
androidComponents {
    onVariants(selector().all()) { variant ->
        variant.resValues.put(
            variant.makeResValueKey("string", "react_native_dev_server_ip"),
            new com.android.build.api.variant.ResValue("localhost", "pinned for reproducible builds"))
    }
}
GRADLE
echo "pinned react_native_dev_server_ip in $G"
