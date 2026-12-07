#!/usr/bin/env bash
# Install the shipped arm64-v8a APK on an x86_64 emulator image that translates ARM code, and
# prove it installs as an arm64 package. Launching it there is attempted and classified:
# React Native's SoLoader picks native libraries for the device's PRIMARY ABI (x86_64 here),
# so an arm64-only APK cannot start on this image (SoLoaderDSONotFoundError). A real arm64
# phone does not have that mismatch. Any other launch failure fails this check. The same
# code is launch- and end-to-end-tested as x86_64 builds in android-emulator-smoke.yml.
set -uo pipefail
APK="$1"; PKG="com.vocabist.app"; OUT=smoke; mkdir -p "$OUT"
adb wait-for-device
echo "[install] device ABIs: $(adb shell getprop ro.product.cpu.abilist | tr -d '\r')"
adb install -r "$APK" | tee "$OUT/install.txt"
grep -q "^Success" "$OUT/install.txt" || { echo "[install] FAILED: adb install"; exit 1; }
adb shell dumpsys package "$PKG" | grep -E "versionName|versionCode|primaryCpuAbi" | tr -d '\r' | tee "$OUT/installed-package.txt"
grep -q "primaryCpuAbi=arm64-v8a" "$OUT/installed-package.txt" || { echo "[install] FAILED: not installed as arm64-v8a"; exit 1; }
echo "[install] installed as arm64-v8a"
if SMOKE_START_SECS="${SMOKE_START_SECS:-120}" bash .github/scripts/emulator-smoke.sh "$APK"; then
  echo "[install] launch smoke passed under ARM translation"
  echo "launch: passed" >> "$OUT/installed-package.txt"
elif grep -q "SoLoaderDSONotFoundError" "$OUT/logcat-app.txt" 2>/dev/null; then
  echo "[install] launch not possible on this x86_64 image (SoLoader looks for lib/x86_64; the APK is arm64-only)"
  echo "launch: not possible on x86_64 emulator (SoLoaderDSONotFoundError, primary ABI mismatch)" >> "$OUT/installed-package.txt"
else
  echo "[install] FAILED: launch failed for another reason"; exit 1
fi
