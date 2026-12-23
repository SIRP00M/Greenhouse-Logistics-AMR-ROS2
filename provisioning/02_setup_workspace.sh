#!/usr/bin/env bash
# Dev-PC (Ubuntu 24.04 x86_64, WSL) environment: venv + sllidar_ros2 (pinned) + colcon build of THIS checkout. Idempotent.
#   02_setup_workspace.sh [--plan|--apply]     (default --plan: read-only; an existing incompatible venv is NEVER modified)
# Fresh environment alongside an existing one:  AMR_VENV=$HOME/amr_venv_new provisioning/02_setup_workspace.sh --apply
# For the Raspberry Pi use deploy/pi5/install.sh instead (headless wheels, systemd).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${AMR_REPO:-$(cd "$HERE/.." && pwd)}"; DEPS="${AMR_DEPS:-$HOME/amr_deps}"; VENV="${AMR_VENV:-$HOME/amr_venv}"
export AMR_DEPS="$DEPS" AMR_VENV="$VENV"
MODE=""
for a in "$@"; do case "$a" in
  --plan|--apply) [ -z "$MODE" ] || [ "$MODE" = "$a" ] || { echo "ABORT: --plan and --apply are mutually exclusive" >&2; exit 2; }; MODE="$a";;
  *) echo "usage: $0 [--plan|--apply]" >&2; exit 2;; esac; done
MODE="${MODE:---plan}"

# All checks before any change (platform, venv, sllidar); python deps + sllidar share the same scripts as the Pi installer
bash "$REPO/scripts/install_python_deps.sh" --profile dev --preflight-only
bash "$REPO/deploy/deps/fetch_sllidar.sh" --check
bash "$REPO/scripts/install_python_deps.sh" --profile dev "$MODE"
if [ "$MODE" = "--plan" ]; then bash "$REPO/deploy/deps/fetch_sllidar.sh" --plan; echo "[plan] colcon build of deps workspace and of $REPO (see this script)"; exit 0; fi

bash "$REPO/deploy/deps/fetch_sllidar.sh"
# shellcheck disable=SC1091
. "$VENV/bin/activate"
set +u; . "/opt/ros/${AMR_ROS_DISTRO:-jazzy}/setup.bash"
(cd "$DEPS" && colcon build --symlink-install)

. "$DEPS/install/setup.bash"; set -u
# 'python -m colcon' so entry-point shebangs point to the venv (plain /usr/bin/colcon bakes /usr/bin/python3)
bash "$REPO/testbench/tools/build.sh"       # honours AMR_BUILD_ROOT; uses the venv interpreter; real exit status
echo OK_WS
