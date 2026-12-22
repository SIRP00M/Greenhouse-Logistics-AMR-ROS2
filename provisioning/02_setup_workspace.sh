#!/usr/bin/env bash
# Dev-PC (WSL/Ubuntu 24.04) environment: venv + sllidar_ros2 (pinned) + colcon build of THIS checkout. Idempotent.
# Run from anywhere:  provisioning/02_setup_workspace.sh   (the repo must already be cloned; no amr_ws parent needed)
# For the Raspberry Pi use deploy/pi5/install.sh instead (headless wheels, systemd).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${AMR_REPO:-$(cd "$HERE/.." && pwd)}"; DEPS="${AMR_DEPS:-$HOME/amr_deps}"; VENV="${AMR_VENV:-$HOME/amr_venv}"
export AMR_DEPS="$DEPS"

# system-site-packages: ROS python (rclpy, serial, cv2) stays visible
[ -d "$VENV" ] || python3 -m venv --system-site-packages "$VENV"
# shellcheck disable=SC1091
. "$VENV/bin/activate"
pip install --upgrade pip
pip install -r "$REPO/requirements/dev.txt"

bash "$REPO/deploy/deps/fetch_sllidar.sh"
set +u; . /opt/ros/jazzy/setup.bash
(cd "$DEPS" && colcon build --symlink-install)

. "$DEPS/install/setup.bash"; set -u
# 'python -m colcon' so entry-point shebangs point to the venv (plain /usr/bin/colcon bakes /usr/bin/python3)
cd "$REPO" && python -m colcon build --symlink-install --base-paths src
echo OK_WS
