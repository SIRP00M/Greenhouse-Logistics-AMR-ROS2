#!/usr/bin/env bash
# Build the workspace with the venv interpreter ('python -m colcon' => entry points use the venv python).
# Usage: build.sh [--clean]   (--clean removes only generated build/ install/ log/ in the checkout)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/../../scripts/amr_env.sh"
cd "$AMR_REPO" || exit 1
[ "${1:-}" = "--clean" ] && rm -rf build install log
python -m colcon build --symlink-install --base-paths src 2>&1 | tail -4
head -1 install/greenhouse_vision/lib/greenhouse_vision/person_detector
