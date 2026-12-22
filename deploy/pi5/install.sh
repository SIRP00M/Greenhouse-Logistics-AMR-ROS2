#!/usr/bin/env bash
# Raspberry Pi 5 (Ubuntu Server 24.04, aarch64) installer. REPEATABLE and NON-DESTRUCTIVE.
#   --plan (default)  print what would be done, change nothing
#   --apply           execute (uses sudo only for apt / usermod / systemd)
# Paths come from the checkout location and HOME (no fixed user or parent dir). Overrides: AMR_REPO, AMR_VENV, AMR_DEPS, AMR_USER.
# NOT YET EXECUTED ON A REAL PI. All ARM64 wheel availability/behaviour below is PENDING Pi validation.
set -euo pipefail
MODE="${1:---plan}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${AMR_REPO:-$(cd "$HERE/../.." && pwd)}"
VENV="${AMR_VENV:-$HOME/amr_venv}"; DEPS_WS="${AMR_DEPS:-$HOME/amr_deps}"; ROS_DISTRO="${AMR_ROS_DISTRO:-jazzy}"
export AMR_DEPS="$DEPS_WS"
case "$MODE" in --plan|--apply) ;; *) echo "usage: $0 [--plan|--apply]"; exit 2;; esac
run() { if [ "$MODE" = "--apply" ]; then echo "[run ] $*"; "$@"; else echo "[plan] $*"; fi; }
note() { echo "== $*"; }

[ "$(uname -m)" = "aarch64" ] || echo "WARNING: not aarch64 ($(uname -m)); this script targets the Pi 5"
. /etc/os-release; [ "${VERSION_ID:-}" = "24.04" ] || echo "WARNING: expected Ubuntu 24.04, found ${VERSION_ID:-?}"
echo "repo=$REPO_DIR venv=$VENV deps=$DEPS_WS user=${AMR_USER:-$USER}"

note "1. ROS 2 $ROS_DISTRO (headless ros-base, no desktop/rviz)"
if [ -f "/opt/ros/$ROS_DISTRO/setup.bash" ]; then echo "   found (skipping)"; else
  echo "   add the ROS apt source first: https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html"
  run sudo apt-get install -y "ros-$ROS_DISTRO-ros-base" "ros-$ROS_DISTRO-diagnostic-msgs" python3-colcon-common-extensions \
      python3-pip python3-venv python3-serial v4l-utils git libgl1
fi

note "2. Python venv (--system-site-packages) + requirements/pi5.txt"
[ -d "$VENV" ] && echo "   venv exists, reusing" || run python3 -m venv --system-site-packages "$VENV"
run "$VENV/bin/pip" install -r "$REPO_DIR/requirements/pi5.txt"
echo "   ultralytics pulls the GUI opencv-python: swap it for the headless wheel (PENDING Pi validation)"
run "$VENV/bin/pip" uninstall -y opencv-python
run "$VENV/bin/pip" install --no-deps opencv-python-headless

note "3. sllidar_ros2 pinned (deploy/deps/sllidar_ros2.pin) into $DEPS_WS"
if [ "$MODE" = "--apply" ]; then bash "$REPO_DIR/deploy/deps/fetch_sllidar.sh"; else bash "$REPO_DIR/deploy/deps/fetch_sllidar.sh" --plan; fi
echo "   build: (cd $DEPS_WS && . /opt/ros/$ROS_DISTRO/setup.bash && colcon build --symlink-install)"

note "4. Build the AMR workspace (manual step)"
echo "   . $REPO_DIR/scripts/amr_env.sh && cd $REPO_DIR && python -m colcon build --symlink-install --base-paths src"
echo "   ('python -m colcon' makes entry points use the venv interpreter)"

note "5. Device access groups"
run sudo usermod -aG dialout,video "${AMR_USER:-$USER}"

note "6. systemd unit rendered from amr.service.in (installed, NOT enabled)"
if [ "$MODE" = "--apply" ]; then bash "$HERE/render_service.sh" | sudo tee /etc/systemd/system/amr.service >/dev/null; sudo systemctl daemon-reload
else echo "[plan] render_service.sh | sudo tee /etc/systemd/system/amr.service  (preview below)"; bash "$HERE/render_service.sh" | sed 's/^/   | /'; fi
echo "   enable at boot ONLY after bench validation:  sudo systemctl enable amr.service"

note "7. Model"
[ -f "$REPO_DIR/yolo11n_ncnn_model/model.ncnn.param" ] && echo "   model present in repo (licence review: docs/MODEL_LICENSE_REVIEW.md)" || echo "   MISSING: set AMR_MODEL_PATH or copy the NCNN model directory"
note "Done ($MODE). Next: deploy/pi5/health_check.sh   (Pi performance is PENDING)"
