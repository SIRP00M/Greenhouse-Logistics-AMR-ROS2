#!/usr/bin/env bash
# Idempotent: clone the pinned sllidar_ros2 into "$AMR_DEPS/src/sllidar_ros2" (never overwrites an existing checkout).
# Usage: fetch_sllidar.sh [--plan]     (--plan prints the commands only)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/sllidar_ros2.pin"
DEPS="${AMR_DEPS:-$HOME/amr_deps}"; DST="$DEPS/src/sllidar_ros2"
run() { if [ "${1:-}" = "--plan" ]; then shift; echo "[plan] $*"; else "$@"; fi; }
MODE="${1:-}"
if [ -d "$DST/.git" ]; then
  have="$(git -C "$DST" rev-parse HEAD)"
  [ "$have" = "$SLLIDAR_COMMIT" ] && echo "sllidar_ros2 already at pinned $SLLIDAR_COMMIT" || echo "WARNING: $DST is at $have, pin is $SLLIDAR_COMMIT (left untouched)"
  exit 0
fi
run $MODE mkdir -p "$DST"
run $MODE git -C "$DST" init -q
run $MODE git -C "$DST" remote add origin "$SLLIDAR_URL"
run $MODE git -C "$DST" fetch -q --depth 1 origin "$SLLIDAR_COMMIT"
run $MODE git -C "$DST" checkout -q FETCH_HEAD
