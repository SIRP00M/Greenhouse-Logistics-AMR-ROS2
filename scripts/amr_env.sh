# Source this file (do not execute):  source scripts/amr_env.sh
# Builds the AMR shell environment from the location of THIS repository checkout and optional overrides.
#   AMR_REPO   repo root          (default: parent of this script's directory)
#   AMR_VENV   python venv        (default: $HOME/amr_venv; skipped if absent)
#   AMR_DEPS   upstream deps ws   (default: $HOME/amr_deps; skipped if absent; holds sllidar_ros2)
#   AMR_ROS_DISTRO                (default: jazzy)
#   AMR_BUILD_ROOT                (default: AMR_REPO; holds build/ install/ log/)
# Layers that do not exist are skipped silently, so the same file works on the PC, in WSL and on the Pi.
_amr_self="${BASH_SOURCE[0]:-$0}"
export AMR_REPO="${AMR_REPO:-$(cd "$(dirname "$_amr_self")/.." && pwd)}"
export AMR_VENV="${AMR_VENV:-$HOME/amr_venv}"
export AMR_DEPS="${AMR_DEPS:-$HOME/amr_deps}"
export AMR_ROS_DISTRO="${AMR_ROS_DISTRO:-jazzy}"

_amr_u=0; case $- in *u*) _amr_u=1;; esac; set +u   # ROS setup scripts are not nounset-clean
# shellcheck disable=SC1091
[ -f "$AMR_VENV/bin/activate" ] && . "$AMR_VENV/bin/activate"
[ -f "/opt/ros/$AMR_ROS_DISTRO/setup.bash" ] && . "/opt/ros/$AMR_ROS_DISTRO/setup.bash"
[ -f "$AMR_DEPS/install/setup.bash" ] && . "$AMR_DEPS/install/setup.bash"
# AMR_BUILD_ROOT: optional separate colcon build/install/log root (clean validation runs); default is the checkout itself
export AMR_BUILD_ROOT="${AMR_BUILD_ROOT:-$AMR_REPO}"
# AMR_SKIP_OVERLAY=1: do not source this workspace's own install overlay (used by the build scripts so a build never sees stale artefacts)
[ -z "${AMR_SKIP_OVERLAY:-}" ] && [ -f "$AMR_BUILD_ROOT/install/setup.bash" ] && . "$AMR_BUILD_ROOT/install/setup.bash"
[ "$_amr_u" = 1 ] && set -u
unset _amr_self _amr_u
