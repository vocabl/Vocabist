#!/usr/bin/env bash
# PostgreSQL 17 client tools (pg_dump, pg_restore, psql) on a GitHub-hosted Ubuntu runner, from the
# PostgreSQL project's signed apt repository (PGDG), independent of every other apt source on the runner.
#
# Why: the runner image ships third-party apt sources (packages.microsoft.com and others). A plain
# `apt-get update` refreshes all of them, and one failing source stops the step: Production content v2
# run 49555394391 (#7) failed with "packages.microsoft.com/ubuntu/24.04/prod ... InRelease 403 Forbidden"
# and "is no longer signed", so the backup gate never ran. This script gives apt a private source set
# that holds only the distribution's own sources and PGDG, so no unrelated repository is ever contacted.
#
# Nothing is weakened:
#   * apt keeps verifying every repository signature (no trusted=yes, no insecure or unauthenticated flags);
#   * the PGDG signing key is fetched over HTTPS and must have the pinned fingerprint, or the script stops;
#   * the installed client must be major 17 (production runs PostgreSQL 17.6).
#
#   install-pg17-client.sh          install, verify, and add the binaries to $GITHUB_PATH
#   install-pg17-client.sh --plan   build and print the private source set only (no network, no sudo);
#                                   PG17_ETC_APT points it at another apt configuration directory (tests)
set -euo pipefail

MAJOR=17
# PostgreSQL Debian/Ubuntu repository signing key (https://www.postgresql.org/download/linux/ubuntu/)
PGDG_KEY_URL="https://www.postgresql.org/media/keys/ACCC4CF8.asc"
PGDG_FPR="B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8"
PGDG_REPO="https://apt.postgresql.org/pub/repos/apt"
KEY="/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc"
ETC_APT="${PG17_ETC_APT:-/etc/apt}"
OS_RELEASE="${PG17_OS_RELEASE:-/etc/os-release}"

die() { echo "::error::install-pg17-client: $*" >&2; exit 1; }

# shellcheck disable=SC1090
. "$OS_RELEASE"
[ "${ID:-}" = "ubuntu" ] || die "expected an Ubuntu runner, found ${ID:-unknown}"
[ -n "${VERSION_CODENAME:-}" ] || die "no VERSION_CODENAME in $OS_RELEASE"

# --- the private source set: the distribution's own sources + PGDG, nothing else
SRC="$(mktemp -d)"
chmod 0755 "$SRC"
: > "$SRC/none.list"                       # stands in for /etc/apt/sources.list (copied below if it has entries)
found=0
if [ -f "$ETC_APT/sources.list.d/ubuntu.sources" ]; then            # Ubuntu 24.04 (deb822)
  cp "$ETC_APT/sources.list.d/ubuntu.sources" "$SRC/ubuntu.sources"; found=1
fi
if [ -f "$ETC_APT/sources.list" ] && grep -Eq '^[[:space:]]*deb[[:space:]]' "$ETC_APT/sources.list"; then
  grep -E '^[[:space:]]*deb(-src)?[[:space:]]' "$ETC_APT/sources.list" > "$SRC/distribution.list"; found=1
fi
[ "$found" = 1 ] || die "no Ubuntu distribution source found in $ETC_APT"
echo "deb [signed-by=$KEY] $PGDG_REPO ${VERSION_CODENAME}-pgdg main" > "$SRC/pgdg.list"
APT_OPTS=(-o "Dir::Etc::sourcelist=$SRC/none.list" -o "Dir::Etc::sourceparts=$SRC" -o "APT::Get::List-Cleanup=0")

if [ "${1:-}" = "--plan" ]; then
  echo "source set: $SRC"
  for f in "$SRC"/*; do echo "== $(basename "$f")"; cat "$f"; done
  echo "apt options: ${APT_OPTS[*]}"
  exit 0
fi

# --- the PGDG signing key, pinned by fingerprint
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP" "$SRC"' EXIT
curl -fsSL --proto '=https' --tlsv1.2 -o "$TMP/pgdg.asc" "$PGDG_KEY_URL"
fpr="$(gpg --show-keys --with-colons "$TMP/pgdg.asc" 2>/dev/null | awk -F: '$1 == "fpr" {print $10; exit}')"
[ "$fpr" = "$PGDG_FPR" ] || die "PGDG key fingerprint '${fpr:-none}' is not the pinned $PGDG_FPR"
sudo install -d -m 0755 "$(dirname "$KEY")"
sudo install -m 0644 "$TMP/pgdg.asc" "$KEY"

# --- install from the private source set (signatures verified by apt as usual)
sudo apt-get "${APT_OPTS[@]}" update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" install -y -qq --no-install-recommends "postgresql-client-$MAJOR"

BIN="/usr/lib/postgresql/$MAJOR/bin"
for t in pg_dump pg_restore psql; do
  v="$("$BIN/$t" --version)" || die "$t is missing in $BIN"
  echo "$v" | grep -Eq " $MAJOR\.[0-9]+" || die "$t is not PostgreSQL $MAJOR: $v"
  echo "$v"
done
if [ -n "${GITHUB_PATH:-}" ]; then echo "$BIN" >> "$GITHUB_PATH"; fi
