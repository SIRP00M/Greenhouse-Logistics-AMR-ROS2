#!/usr/bin/env bash
# Build then run colcon tests for all packages (src/ only). Usage: testbench/tools/colcon_test.sh
# AMR_BUILD_ROOT=<dir> keeps build/install/log (and test results) out of the checkout, e.g. an empty dir for a stale-artefact-free run.
# Exit status: 0 only if build, test AND test-result all succeeded; otherwise the first failing colcon status.
# A failed build aborts before install/setup.bash (possibly stale) is sourced.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
AMR_SKIP_OVERLAY=1; export AMR_SKIP_OVERLAY
. "$HERE/../../scripts/amr_env.sh"
unset AMR_SKIP_OVERLAY     # a build must not see this workspace's own (possibly stale) overlay
R="$AMR_BUILD_ROOT"; mkdir -p "$R" || exit 1
cd "$AMR_REPO" || exit 1
export PYTHONDONTWRITEBYTECODE=1 ROS_LOCALHOST_ONLY=1
colcon() { python -m colcon --log-base "$R/log" "$@"; }
show() { printf '%s\n' "$1" | grep -E "$2" | head -"$3"; }        # display filter only; never used for the exit status

out="$(colcon build --build-base "$R/build" --install-base "$R/install" --symlink-install --base-paths src 2>&1)"; rc=$?
show "$out" "Warning|Summary|rror" 10
[ "$rc" -eq 0 ] || { echo "ABORT: colcon build failed (exit $rc); stale artefacts under $R/install were NOT sourced" >&2; exit "$rc"; }
[ -f "$R/install/setup.bash" ] || { echo "ABORT: build reported success but $R/install/setup.bash is missing" >&2; exit 1; }
. "$R/install/setup.bash"

out="$(colcon test --build-base "$R/build" --install-base "$R/install" --test-result-base "$R/build" --base-paths src --event-handlers console_direct+ 2>&1)"; trc=$?
show "$out" "passed|failed|skipped|Summary|collected|Ran" 20
out="$(colcon test-result --test-result-base "$R/build" 2>&1)"; rrc=$?
printf '%s\n' "$out" | tail -12
[ "$trc" -eq 0 ] || echo "FAIL: colcon test exited $trc" >&2
[ "$rrc" -eq 0 ] || echo "FAIL: colcon test-result exited $rrc" >&2
[ "$trc" -ne 0 ] && exit "$trc"
exit "$rrc"
