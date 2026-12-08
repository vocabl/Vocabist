#!/usr/bin/env bash
# Verify a built Vocabist APK. Usage: verify-apk.sh <apk> <report-file>
# Expected package/version come from frontend/app.json so they cannot drift.
set -euo pipefail

APK="${1:?apk path}"
REPORT="${2:?report path}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
PROD_URL_HOST="vocabist-api-staging.onrender.com"

fail() { echo "VERIFY FAILED: $*" >&2; exit 1; }
say() { echo "$*" | tee -a "$REPORT"; }

: >"$REPORT"
[ -s "$APK" ] || fail "APK missing or empty: $APK"

latest() { ls -d "$SDK"/build-tools/*/"$1" 2>/dev/null | sort -V | tail -1; }
AAPT2="$(latest aapt2)"; APKSIGNER="$(latest apksigner)"
[ -x "$AAPT2" ] || fail "aapt2 not found under $SDK/build-tools"
[ -x "$APKSIGNER" ] || fail "apksigner not found under $SDK/build-tools"

EXPECT_PKG="$(node -p "require('$ROOT/frontend/app.json').expo.android.package")"
EXPECT_VER="$(node -p "require('$ROOT/frontend/app.json').expo.version")"
EXPECT_CODE="$(node -p "require('$ROOT/frontend/app.json').expo.android.versionCode")"

say "file:         $APK"
say "size_bytes:   $(stat -c %s "$APK")"
say "sha256:       $(sha256sum "$APK" | cut -d' ' -f1)"

# 1. Archive integrity
unzip -tq "$APK" >/dev/null || fail "zip archive is corrupt"
say "archive:      valid"

# 2. Package, version, architecture
BADGING="$("$AAPT2" dump badging "$APK")"
PKG_LINE="$(grep -m1 '^package:' <<<"$BADGING")"
PKG="$(sed -n "s/^package: name='\([^']*\)'.*/\1/p" <<<"$PKG_LINE")"
CODE="$(sed -n "s/.*versionCode='\([^']*\)'.*/\1/p" <<<"$PKG_LINE")"
VER="$(sed -n "s/.*versionName='\([^']*\)'.*/\1/p" <<<"$PKG_LINE")"
NATIVE="$(sed -n "s/^native-code: *//p" <<<"$BADGING" | tr -d "'")"
say "package:      $PKG"
say "versionName:  $VER"
say "versionCode:  $CODE"
say "native-code:  $NATIVE"
[ "$PKG" = "$EXPECT_PKG" ] || fail "package '$PKG' != '$EXPECT_PKG'"
[ "$VER" = "$EXPECT_VER" ] || fail "versionName '$VER' != '$EXPECT_VER'"
[ "$CODE" = "$EXPECT_CODE" ] || fail "versionCode '$CODE' != '$EXPECT_CODE'"
[ "$NATIVE" = "arm64-v8a" ] || fail "native-code is '$NATIVE', expected only arm64-v8a"
# Permissions: the microphone is declared for Speaking practice (requested only when the
# learner taps Record); permissions blocked in app.json must stay absent.
PERMS="$(sed -n "s/^uses-permission: name='\([^']*\)'.*/\1/p" <<<"$BADGING" | sort | tr '\n' ' ')"
say "permissions:  $PERMS"
grep -q "android.permission.RECORD_AUDIO" <<<"$PERMS" || fail "RECORD_AUDIO missing: Speaking practice cannot record"
for p in android.permission.SYSTEM_ALERT_WINDOW android.permission.READ_EXTERNAL_STORAGE android.permission.WRITE_EXTERNAL_STORAGE; do
  if grep -q "$p " <<<"$PERMS "; then fail "$p must not be in the APK"; fi
done
LIBDIRS="$(unzip -Z1 "$APK" | sed -n 's#^lib/\([^/]*\)/.*#\1#p' | sort -u | tr '\n' ' ')"
say "lib_dirs:     $LIBDIRS"
[ "$LIBDIRS" = "arm64-v8a " ] || fail "unexpected lib ABIs: $LIBDIRS"

# Reproducible build: no build-machine address in the resources (android-reproducible.sh)
DEVIP="$("$AAPT2" dump resources "$APK" | grep -A2 "string/react_native_dev_server_ip" | sed -n 's/.*"\(.*\)".*/\1/p' | head -1)"
say "dev_server_ip_res: ${DEVIP:-absent}"
[ -z "$DEVIP" ] || [ "$DEVIP" = "localhost" ] || fail "react_native_dev_server_ip is '$DEVIP' (build machine address; build not reproducible)"

# No per-build encrypted dependency-info block (signing-block id 0x504b4453, "SDKP"):
python3 - "$APK" <<'PY' || fail "APK contains AGP's encrypted dependency-info block (not reproducible)"
import struct, sys
d = open(sys.argv[1], "rb").read()
i = d.rfind(b"APK Sig Block 42")
if i < 0: sys.exit(0)
size = struct.unpack("<Q", d[i - 8:i])[0]
start, p = i + 16 - size - 8, i + 16 - size
while p < i - 8:
    n, bid = struct.unpack("<QI", d[p:p + 12])
    if bid == 0x504b4453: sys.exit(1)
    p += 8 + n
PY
say "dependency_info_block: absent"

# 3. Signature
SIGN="$("$APKSIGNER" verify --verbose --print-certs "$APK")" || fail "apksigner verify failed"
echo "$SIGN" | grep -q "Verifies" || fail "apksigner did not report Verifies"
# Line prefix differs by scheme ("Signer #1 ...", "V2 Signer: ...").
DN="$(sed -n 's/.*certificate DN: //p' <<<"$SIGN" | head -1)"
CERT256="$(sed -n 's/.*certificate SHA-256 digest: //p' <<<"$SIGN" | head -1)"
[ -n "$DN" ] || { echo "$SIGN" >&2; fail "could not read the signer certificate from apksigner output"; }
SCHEMES="$(sed -n "s/^Verified using \(v[0-9.]*\) scheme.*: true/\1/p" <<<"$SIGN" | tr "\n" " ")"
say "signature:    verified; schemes: $SCHEMES"
say "signer_dn:    $DN"
say "signer_sha256:$CERT256"
if grep -q "CN=Android Debug" <<<"$DN"; then
  say "signing:      DEBUG key (installable preview, NOT a Play Store release signature)"
else
  say "signing:      non-debug key"
fi

# 4. Embedded configuration
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
unzip -q "$APK" 'assets/*' -d "$WORK" || true
BUNDLE="$WORK/assets/index.android.bundle"
[ -s "$BUNDLE" ] || fail "JS bundle assets/index.android.bundle not found"
grep -aq "https://$PROD_URL_HOST" "$BUNDLE" || fail "production API URL not found in the JS bundle"
say "api_url:      https://$PROD_URL_HOST found in bundle"

# This commit's bundle (not a stale artifact) and the startup diagnostics.
if [ -n "${EXPO_PUBLIC_BUILD_ID:-}" ]; then
  grep -aqF "$EXPO_PUBLIC_BUILD_ID" "$BUNDLE" || fail "build id $EXPO_PUBLIC_BUILD_ID not in bundle (stale bundle?)"
  say "build_id:     $EXPO_PUBLIC_BUILD_ID found in bundle"
fi
# Hermes stores strings with non-ASCII characters as UTF-16LE, so search both encodings.
has_str() {
  python3 - "$BUNDLE" "$1" <<'PY'
import sys
data = open(sys.argv[1], 'rb').read()
s = sys.argv[2]
sys.exit(0 if s.encode('utf-8') in data or s.encode('utf-16-le') in data else 1)
PY
}
for s in "Vocabist is taking too long to start" "Still connecting" "nav.decision" "react.root.mounted"; do
  has_str "$s" || fail "expected startup string missing from bundle: $s"
done
say "startup:      stall panel, loading text and startup trace present"
if [ "${EXPO_PUBLIC_STARTUP_DIAGNOSTICS:-}" = "1" ]; then
  has_str "VOCABIST DIAGNOSTIC" || fail "diagnostic build without the diagnostic banner"
  say "diagnostics:  banner ENABLED (diagnostic build)"
else
  say "diagnostics:  banner disabled (release build)"
fi
# Expo Router routes compiled in (require.context keys).
for r in "./_layout.tsx" "./index.tsx" "./(tabs)/home.tsx" "./(auth)/welcome.tsx"; do
  grep -aqF "$r" "$BUNDLE" || fail "route $r missing from bundle"
done
say "routes:       _layout, index, (tabs)/home, (auth)/welcome present"
ACT="$(sed -n "s/^launchable-activity: name='\([^']*\)'.*/\1/p" <<<"$BADGING")"
say "launcher:     $ACT"
[ "$ACT" = "$EXPECT_PKG.MainActivity" ] || fail "launchable activity is '$ACT'"
# GWP-ASan off (frontend/plugins/withGwpAsanDisabled.js; facebook/hermes#1873).
GWP="$("$AAPT2" dump xmltree --file AndroidManifest.xml "$APK" 2>/dev/null | grep -A0 -i "gwpAsanMode" | head -1)"
grep -q "gwpAsanMode" <<<"$GWP" || fail "android:gwpAsanMode missing from the manifest"
say "gwp_asan:     disabled in the manifest (Hermes #1873 workaround)"

# Hard failures: development tunnels / private LAN addresses / secrets.
BAD='trycloudflare\.com|ngrok|(^|[^0-9])192\.168\.[0-9]+\.[0-9]+|nvapi-[A-Za-z0-9_-]{10,}|SUPABASE_SERVICE_ROLE|service_role|emergentagent'
if grep -raEl "$BAD" "$WORK/assets" >/dev/null; then
  grep -raEo "$BAD" "$WORK/assets" | sort | uniq -c | head -20 >&2
  fail "development address or secret-like string embedded in assets"
fi
say "forbidden:    none of (tunnel hosts, 192.168.x.x, API-key/service-role strings) in assets"
# Informational: framework code may legitimately mention these words.
say "info_localhost_mentions_in_bundle: $(grep -ao 'localhost' "$BUNDLE" | wc -l)"
say "info_10.0.2.2_mentions_in_bundle:  $(grep -ao '10\.0\.2\.2' "$BUNDLE" | wc -l)"
say "RESULT: all checks passed"
