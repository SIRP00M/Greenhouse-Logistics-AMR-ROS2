#!/usr/bin/env bash
# Run a command inside the AMR env (venv + ROS + built workspace) with local-only, isolated DDS.
# Usage: testbench/run_env.sh python -m pytest -q tests        (see scripts/amr_env.sh for overrides)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/../scripts/amr_env.sh"
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOCALHOST_ONLY=1 ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-$((100 + RANDOM % 100))}
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$HERE:${PYTHONPATH:-}"
cd "$HERE" && exec "$@"
