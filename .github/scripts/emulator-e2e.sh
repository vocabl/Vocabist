#!/usr/bin/env bash
# Runs inside the Android emulator step (android-emulator-smoke.yml):
#   1. the production-configured release build: launch / onboarding / sign-in / relaunch smoke
#   2. the end-to-end build (same code; API address http://10.0.2.2:8000 = the runner's
#      throwaway e2e API): authenticated UI checks without NVIDIA, with the NVIDIA stub,
#      and as an administrator; API checks with the stub in between.
# Results: smoke/ (screenshots, UI dumps, logcat, ui-results.json).
set -uo pipefail
PROD_APK="$1"; E2E_APK="$2"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PKG="com.vocabist.app"
status=0

adb wait-for-device
adb logcat -c
bash "$ROOT/.github/scripts/emulator-smoke.sh" "$PROD_APK" || status=1

echo "[e2e] installing the end-to-end build"
adb uninstall "$PKG" >/dev/null 2>&1 || true
adb install -r "$E2E_APK" >/dev/null || { echo "[e2e] install failed"; exit 1; }
adb shell pm revoke "$PKG" android.permission.RECORD_AUDIO >/dev/null 2>&1 || true

python3 "$ROOT/.github/scripts/ui_e2e.py" base || status=1

echo "[e2e] restarting the API with the local NVIDIA stub"
# fully detached (no inherited stdout/stdin), or the emulator step waits for it forever
nohup python3 "$ROOT/.github/scripts/nvidia_stub.py" > "$ROOT/e2e-work/stub.log" 2>&1 < /dev/null &
STUB=$!
sleep 2
bash "$ROOT/.github/scripts/e2e-stack.sh" restart-api stub || status=1
( cd "$ROOT/backend" && E2E_WORK="$ROOT/e2e-work" python tests/e2e/api_e2e.py --phase nvidia ) || status=1
python3 "$ROOT/.github/scripts/ui_e2e.py" nvidia || status=1
python3 "$ROOT/.github/scripts/ui_e2e.py" admin || status=1

adb logcat -d -b crash > smoke/logcat-crash-buffer.txt || true
adb logcat -d > smoke/logcat-e2e-full.txt || true
if grep -E "FATAL EXCEPTION|ANR in $PKG|>>> $PKG <<<" smoke/logcat-e2e-full.txt; then echo "[e2e] crash or ANR (Java or native)"; status=1; fi
if ls smoke/crash-*.txt >/dev/null 2>&1; then echo "[e2e] crash reports: $(ls smoke/crash-*.txt | tr '\n' ' ')"; status=1; fi
grep -E "$PKG|ReactNativeJS|AndroidRuntime| F DEBUG | F libc " smoke/logcat-e2e-full.txt > smoke/logcat-e2e-app.txt || true
rm -f smoke/logcat-e2e-full.txt
cp "$ROOT/e2e-work/api-results.json" smoke/ 2>/dev/null || true
# Leave no process behind: the emulator step waits for every child it started.
kill "$STUB" 2>/dev/null || true
bash "$ROOT/.github/scripts/e2e-stack.sh" stop >/dev/null 2>&1 || true
pkill -f nvidia_stub.py 2>/dev/null || true
echo "[e2e] finished with status $status"
exit $status
