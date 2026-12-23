#!/usr/bin/env bash
# Build the workspace with the venv interpreter ('python -m colcon' => entry points use the venv python).
# Usage: build.sh [--clean]   (--clean removes only generated build/ install/ log/ under $AMR_BUILD_ROOT, default the checkout)
# For a validation run free of stale artefacts: AMR_BUILD_ROOT=/some/empty/dir build.sh   (also honoured by scripts/amr_env.sh)
# Exit status is colcon's own: a failed build aborts BEFORE any (possibly stale) install artefact is inspected.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
AMR_SKIP_OVERLAY=1; export AMR_SKIP_OVERLAY
. "$HERE/../../scripts/amr_env.sh"
unset AMR_SKIP_OVERLAY     # a build must not see this workspace's own (possibly stale) overlay
R="$AMR_BUILD_ROOT"; mkdir -p "$R" || exit 1
cd "$AMR_REPO" || exit 1
[ "${1:-}" = "--clean" ] && rm -rf "$R/build" "$R/install" "$R/log"
out="$(python -m colcon --log-base "$R/log" build --build-base "$R/build" --install-base "$R/install" --symlink-install --base-paths src 2>&1)"; rc=$?
printf '%s\n' "$out" | tail -4          # display only; the status below comes from colcon itself
[ "$rc" -eq 0 ] || { echo "ABORT: colcon build failed (exit $rc); nothing under $R/install was inspected" >&2; exit "$rc"; }
exe="$R/install/greenhouse_vision/lib/greenhouse_vision/person_detector"
[ -f "$exe" ] || { echo "ABORT: build reported success but $exe is missing" >&2; exit 1; }
head -1 "$exe"
