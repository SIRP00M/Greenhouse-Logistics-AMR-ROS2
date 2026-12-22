#!/usr/bin/env bash
# Build then run colcon tests for all packages (src/ only). Usage: testbench/tools/colcon_test.sh
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/../../scripts/amr_env.sh"
cd "$AMR_REPO" || exit 1
export PYTHONDONTWRITEBYTECODE=1 ROS_LOCALHOST_ONLY=1
python -m colcon build --symlink-install --base-paths src 2>&1 | grep -E "Warning|Summary|rror" | head
. install/setup.bash
python -m colcon test --base-paths src --event-handlers console_direct+ 2>&1 | grep -E "passed|failed|skipped|Summary|collected|Ran" | head -20
python -m colcon test-result --test-result-base build | tail -12
