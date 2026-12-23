#!/usr/bin/env bash
# Acquire or VERIFY the pinned sllidar_ros2 in "$AMR_DEPS/src/sllidar_ros2". Never resets, overwrites, deletes or moves an existing directory.
#   fetch_sllidar.sh           acquire if absent/empty, otherwise verify
#   fetch_sllidar.sh --plan    same checks, acquisition only printed
#   fetch_sllidar.sh --check   read-only verification (absent is OK: it would be fetched)
# Existing checkout must: be its own git toplevel, have origin == pinned URL, HEAD == pinned commit, and a clean working tree.
# Test hook: AMR_SLLIDAR_PIN (file with SLLIDAR_URL / SLLIDAR_COMMIT).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1090
. "${AMR_SLLIDAR_PIN:-$HERE/sllidar_ros2.pin}"
DEPS="${AMR_DEPS:-$HOME/amr_deps}"; DST="$DEPS/src/sllidar_ros2"
MODE="${1:-}"; case "$MODE" in ""|--plan|--check) ;; *) echo "usage: $0 [--plan|--check]" >&2; exit 2;; esac
fail() {
  echo "ABORT: $DST $1" >&2
  echo "Nothing was changed. This script never resets or overwrites. To recover, inspect it (git -C '$DST' status; git -C '$DST' log -1)," >&2
  echo "then either fix it yourself, or move it aside DELIBERATELY and re-run:  mv '$DST' '$DST.old'  (pin: $SLLIDAR_COMMIT)" >&2
  exit 1
}
strip() { local u="${1%/}"; echo "${u%.git}"; }
if [ -e "$DST" ] || [ -L "$DST" ]; then
  [ -d "$DST" ] || fail "exists but is not a directory"
  if [ -z "$(ls -A "$DST")" ]; then STATE=empty
  elif [ ! -e "$DST/.git" ]; then fail "is a non-empty directory that is not a git checkout (unexpected content)"
  else
    top="$(git -C "$DST" rev-parse --show-toplevel 2>/dev/null)" || fail "has unreadable git metadata (interrupted fetch?)"
    [ "$(cd "$top" && pwd -P)" = "$(cd "$DST" && pwd -P)" ] || fail "is inside another repository ($top), not its own checkout"
    origin="$(git -C "$DST" remote get-url origin 2>/dev/null)" || fail "has no 'origin' remote"
    [ "$(strip "$origin")" = "$(strip "$SLLIDAR_URL")" ] || fail "has origin '$origin', expected '$SLLIDAR_URL'"
    have="$(git -C "$DST" rev-parse --verify -q HEAD)" || fail "has no commit checked out (interrupted fetch?)"
    [ "$have" = "$SLLIDAR_COMMIT" ] || fail "is at $have, pin is $SLLIDAR_COMMIT"
    dirty="$(git -C "$DST" status --porcelain)"
    [ -z "$dirty" ] || fail "has local changes (working tree not clean):
$(echo "$dirty" | head -10)"
    echo "sllidar_ros2 verified: pinned $have, origin ok, clean tree"; exit 0
  fi
else STATE=absent; fi
[ "$MODE" = "--check" ] && { echo "sllidar_ros2 not present ($STATE); would be fetched at $SLLIDAR_COMMIT"; exit 0; }
TMP="$DST.partial.$$"
if [ "$MODE" = "--plan" ]; then
  echo "[plan] git init + fetch --depth 1 origin $SLLIDAR_COMMIT into $TMP, verify HEAD, then move to $DST"; exit 0
fi
mkdir -p "$(dirname "$DST")"; mkdir "$TMP"; trap 'rm -rf "$TMP"' EXIT      # only ever removes the temp dir created above
git -C "$TMP" init -q
git -C "$TMP" remote add origin "$SLLIDAR_URL"
git -C "$TMP" fetch -q --depth 1 origin "$SLLIDAR_COMMIT"
git -C "$TMP" checkout -q FETCH_HEAD
got="$(git -C "$TMP" rev-parse HEAD)"
[ "$got" = "$SLLIDAR_COMMIT" ] || { echo "ABORT: fetched $got != pin $SLLIDAR_COMMIT (nothing installed)" >&2; exit 1; }
[ "$STATE" = empty ] && rmdir "$DST"                                       # rmdir: only succeeds on an EMPTY directory
mv "$TMP" "$DST"; trap - EXIT
echo "sllidar_ros2 fetched and verified at pinned $got"
