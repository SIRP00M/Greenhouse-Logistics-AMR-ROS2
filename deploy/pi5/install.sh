#!/usr/bin/env bash
# Raspberry Pi 5 (Ubuntu Server 24.04, aarch64) installer. REPEATABLE and NON-DESTRUCTIVE; default is a read-only plan.
#   --plan (default)  print what would be done, change nothing
#   --apply           execute (sudo only for apt; usermod/systemd ONLY with --with-service)
#   --with-service    ALSO add device groups and install (never enable/start) the systemd unit. Default: development/simulation only.
#   --with-optional   ALSO install optional apt packages (v4l-utils, libgl1)
#   --with-tests     ALSO install what the testbench needs: pytest/psutil (requirements/test.txt) and rosbag2 + mcap + ros-dev-tools (apt)
# Everything is validated BEFORE the first change: platform (Ubuntu 24.04 + aarch64 only), existing venv, existing sllidar checkout.
# An incompatible existing venv/checkout is never repaired, deleted or overwritten: the script stops (exit 3 / 1) with instructions.
# Paths come from the checkout location and HOME. Overrides: AMR_REPO, AMR_VENV, AMR_DEPS, AMR_USER.
# Wheel set validated on a real Pi 5 in simulation only (Phase 2C.2/2C.3); NO physical-hardware validation. 2D.2 hardening: PENDING Pi run.
set -euo pipefail
MODE=""; WITH_SERVICE=0; WITH_OPTIONAL=0; WITH_TESTS=0
usage() { echo "usage: $0 [--plan|--apply] [--with-service] [--with-optional] [--with-tests]" >&2; exit 2; }
for a in "$@"; do case "$a" in
  --plan|--apply) [ -z "$MODE" ] || [ "$MODE" = "$a" ] || { echo "ABORT: --plan and --apply are mutually exclusive" >&2; exit 2; }; MODE="$a";;
  --with-service) WITH_SERVICE=1;; --with-optional) WITH_OPTIONAL=1;; --with-tests) WITH_TESTS=1;; *) usage;; esac; done
MODE="${MODE:---plan}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${AMR_REPO:-$(cd "$HERE/../.." && pwd)}"
VENV="${AMR_VENV:-$HOME/amr_venv}"; DEPS_WS="${AMR_DEPS:-$HOME/amr_deps}"; ROS_DISTRO="${AMR_ROS_DISTRO:-jazzy}"
export AMR_VENV="$VENV" AMR_DEPS="$DEPS_WS"
# shellcheck disable=SC1091
. "$REPO_DIR/scripts/amr_platform.sh"
run() { if [ "$MODE" = "--apply" ]; then echo "[run ] $*"; "$@"; else echo "[plan] $*"; fi; }
note() { echo "== $*"; }

note "0. Preflight (read-only): platform, existing venv, existing sllidar checkout"
amr_require_platform aarch64
echo "repo=$REPO_DIR venv=$VENV deps=$DEPS_WS user=${AMR_USER:-$USER} mode=$MODE"
bash "$REPO_DIR/scripts/install_python_deps.sh" --profile pi5 --preflight-only
bash "$REPO_DIR/deploy/deps/fetch_sllidar.sh" --check

note "1. System packages (ROS 2 $ROS_DISTRO headless ros-base; no desktop/rviz)"
# Real dpkg status per package: only "install ok installed" counts (a removed package with leftover config does NOT).
pkg_ok() { [ "$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null || true)" = "install ok installed" ]; }
missing() { for p in "$@"; do pkg_ok "$p" || echo "$p"; done; }
APT_MANDATORY="ros-$ROS_DISTRO-ros-base ros-$ROS_DISTRO-diagnostic-msgs python3-colcon-common-extensions python3-pip python3-venv python3-serial git"
APT_OPTIONAL="v4l-utils libgl1"   # camera diagnostics / not needed by the headless OpenCV wheel
[ -f "/opt/ros/$ROS_DISTRO/setup.bash" ] || echo "   ROS setup.bash missing: add the apt source first: https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html"
[ "$WITH_TESTS" = 1 ] && APT_MANDATORY="$APT_MANDATORY ros-dev-tools ros-$ROS_DISTRO-rosbag2 ros-$ROS_DISTRO-rosbag2-storage-mcap"   # mirrors provisioning/01 (PC-validated list)
MISS_M="$(missing $APT_MANDATORY)"; MISS_O="$(missing $APT_OPTIONAL)"
if [ -n "$MISS_M" ]; then run sudo apt-get install -y $MISS_M; else echo "   mandatory packages present"; fi
if [ -z "$MISS_O" ]; then echo "   optional packages present"
elif [ "$WITH_OPTIONAL" = 1 ]; then run sudo apt-get install -y $MISS_O
else echo "   optional missing (not installed; use --with-optional): $MISS_O"; fi

note "2. Python venv (--system-site-packages): CPU-only torch from the CPU index, then requirements/pi5.txt under constraints"
bash "$REPO_DIR/scripts/install_python_deps.sh" --profile pi5 "$MODE" $([ "$WITH_TESTS" = 1 ] && echo --with-test)

note "3. sllidar_ros2 pinned (deploy/deps/sllidar_ros2.pin) into $DEPS_WS"
if [ "$MODE" = "--apply" ]; then bash "$REPO_DIR/deploy/deps/fetch_sllidar.sh"; else bash "$REPO_DIR/deploy/deps/fetch_sllidar.sh" --plan; fi
echo "   then build it ONCE (provisioning/ is x86 PC only, do not use it here):"
echo "     . /opt/ros/$ROS_DISTRO/setup.bash && (cd $DEPS_WS && colcon build --symlink-install)"

note "4. Build the AMR workspace (manual step)"
echo "   . $REPO_DIR/scripts/amr_env.sh && cd $REPO_DIR && python -m colcon build --symlink-install --base-paths src"
echo "   ('python -m colcon' makes entry points use the venv interpreter)"

note "5. Device access groups + systemd unit (only with --with-service)"
if [ "$WITH_SERVICE" = 1 ]; then
  U="${AMR_USER:-$USER}"
  if id -nG "$U" | tr ' ' '\n' | grep -qx dialout && id -nG "$U" | tr ' ' '\n' | grep -qx video; then echo "   groups already set"
  else run sudo usermod -aG dialout,video "$U"; fi
  UNIT="${AMR_SYSTEMD_UNIT_DIR:-/etc/systemd/system}/amr.service"; NEW="$(bash "$HERE/render_service.sh")"
  if [ -e "$UNIT" ] && [ "$(cat "$UNIT")" = "$NEW" ]; then echo "   $UNIT already up to date"
  elif [ -e "$UNIT" ]; then echo "ABORT: $UNIT exists and differs from the rendered unit; not overwriting. Compare and replace it deliberately." >&2; exit 1
  elif [ "$MODE" = "--apply" ]; then printf '%s\n' "$NEW" | sudo tee "$UNIT" >/dev/null; sudo systemctl daemon-reload
  else echo "[plan] write $UNIT (preview below)"; printf '%s\n' "$NEW" | sed 's/^/   | /'; fi
  echo "   installed, NOT enabled/started. Enable ONLY after bench validation:  sudo systemctl enable amr.service"
else echo "   skipped (development/simulation install). Production service: re-run with --with-service"; fi

note "6. Model"
[ -f "$REPO_DIR/yolo11n_ncnn_model/model.ncnn.param" ] && echo "   model present in repo (licence review: docs/MODEL_LICENSE_REVIEW.md)" || echo "   MISSING: set AMR_MODEL_PATH or copy the NCNN model directory"
note "Done ($MODE). Next: deploy/pi5/verify_env.sh --profile pi5, then deploy/pi5/health_check.sh   (Pi performance is PENDING)"
