#!/usr/bin/env bash
# Emulator smoke test for the Vocabist release build (see android-emulator-smoke.yml).
# Evidence (screenshots, UI dumps, filtered logcat) is written to ./smoke/.
set -euo pipefail

APK="${1:?apk path}"
PKG="com.vocabist.app"
OUT="smoke"
mkdir -p "$OUT"

START_SECS="${SMOKE_START_SECS:-120}"
log() { echo "[smoke] $*"; }

save_logcat() {   # keep the app's log lines as evidence (also on failure)
  adb logcat -d > "$OUT/logcat-full.txt" 2>/dev/null || true
  grep -E "$PKG|ReactNativeJS|AndroidRuntime|FATAL|libc|DEBUG" "$OUT/logcat-full.txt" > "$OUT/logcat-app.txt" || true
  rm -f "$OUT/logcat-full.txt"
}
trap 'rc=$?; [ $rc -ne 0 ] && { save_logcat; grep -E "FATAL|AndroidRuntime" "$OUT/logcat-app.txt" | head -20; }; exit $rc' EXIT

start_app() {
  adb shell am start -W -n "$PKG/.MainActivity" 2>&1 | sed 's/^/[smoke] am: /' || true
}

dump() {   # dump <name>: UI hierarchy + screenshot
  adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1 || true
  adb pull /sdcard/ui.xml "$OUT/$1.xml" >/dev/null 2>&1 || true
  adb exec-out screencap -p > "$OUT/$1.png" 2>/dev/null || true
}

wait_for_text() {   # wait_for_text <text> <seconds> <name>
  local text="$1" secs="$2" name="$3" i
  for ((i = 0; i < secs; i += 3)); do
    dump "$name"
    if grep -qF "text=\"$text\"" "$OUT/$name.xml" 2>/dev/null; then
      log "found \"$text\" after ~${i}s"
      return 0
    fi
    sleep 3
  done
  log "FAILED: \"$text\" not shown within ${secs}s"
  return 1
}

tap_text() {   # tap the centre of the first node whose text is <text>
  local text="$1" name="$2" bounds x1 y1 x2 y2
  dump "$name"
  bounds="$(grep -oE "text=\"$text\"[^>]*bounds=\"\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]\"" "$OUT/$name.xml" | head -1 |
            grep -oE '\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]' || true)"
  if [ -z "$bounds" ]; then   # the label may sit in a child of the pressable
    bounds="$(grep -oE "text=\"$text\".{0,400}" "$OUT/$name.xml" | grep -oE 'bounds="\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]"' | head -1 |
              grep -oE '\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]' || true)"
  fi
  [ -n "$bounds" ] || { log "FAILED: cannot find \"$text\" to tap"; return 1; }
  read -r x1 y1 x2 y2 < <(echo "$bounds" | sed 's/\]\[/ /; s/[][]//g; s/,/ /g')
  adb shell input tap $(((x1 + x2) / 2)) $(((y1 + y2) / 2))
  log "tapped \"$text\""
}

adb wait-for-device
adb shell getprop ro.build.version.release | sed 's/^/[smoke] android /'
adb logcat -c
log "installing $(du -h "$APK" | cut -f1) APK"
adb install -r "$APK" >/dev/null

log "1. cold start"
start_app
wait_for_text "Get started" "$START_SECS" "01-welcome"
wait_for_text "I already have an account" 10 "01-welcome"

log "2. navigation without network writes"
tap_text "Get started" "02-before-tap"
sleep 4
dump "02-get-started"
grep -q "package=\"$PKG\"" "$OUT/02-get-started.xml" || { log "FAILED: the app is not in the foreground"; exit 1; }
grep -qF "text=\"I already have an account\"" "$OUT/02-get-started.xml" && { log "FAILED: still on the welcome screen"; exit 1; }
log "onboarding opened"
adb shell input keyevent KEYCODE_BACK
wait_for_text "I already have an account" 30 "03-back"
tap_text "I already have an account" "03-before-tap"
sleep 4
dump "04-sign-in"
grep -qiE 'text="[^"]*(password|email)[^"]*"' "$OUT/04-sign-in.xml" || { log "FAILED: sign-in screen not shown"; exit 1; }
log "sign-in screen shown"

log "3. force-stop and relaunch"
adb shell am force-stop "$PKG"
sleep 2
start_app
wait_for_text "Get started" "$START_SECS" "05-relaunch"

log "4. crash check"
adb logcat -d > "$OUT/logcat-full.txt" || true
PID_LINES="$(grep -E "FATAL EXCEPTION|ANR in $PKG|Process: $PKG" "$OUT/logcat-full.txt" || true)"
grep -E "$PKG|ReactNativeJS|AndroidRuntime" "$OUT/logcat-full.txt" > "$OUT/logcat-app.txt" || true
rm -f "$OUT/logcat-full.txt"     # keep only the app's lines as evidence
if [ -n "$PID_LINES" ]; then
  echo "$PID_LINES"
  log "FAILED: crash or ANR"
  exit 1
fi
log "RESULT: all smoke checks passed"
