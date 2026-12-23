#!/usr/bin/env bash
# Run a command inside the AMR env (venv + ROS + built workspace) with local-only, isolated DDS.
# Usage: testbench/run_env.sh python -m pytest -q tests        (see scripts/amr_env.sh for overrides)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/../scripts/amr_env.sh"
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOCALHOST_ONLY=1 ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-$((100 + RANDOM % 100))}
# environment profile recorded in run manifests (pi5 = Pi 5 aarch64, dev = development PC x86_64); override with AMR_ENV_PROFILE
case "$(uname -m)" in aarch64) _p=pi5;; x86_64) _p=dev;; *) _p=unknown;; esac; export AMR_ENV_PROFILE="${AMR_ENV_PROFILE:-$_p}"; unset _p
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$HERE:${PYTHONPATH:-}"
cd "$HERE" && exec "$@"
