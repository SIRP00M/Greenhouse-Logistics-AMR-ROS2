#!/usr/bin/env bash
# usage: pytest_pkg.sh <package dir under src/> [pytest args]   (runs in-package tests with the AMR env)
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/../../scripts/amr_env.sh"
export PYTHONDONTWRITEBYTECODE=1 ROS_LOCALHOST_ONLY=1
cd "$AMR_REPO/src/$1" && shift && exec python -m pytest -p no:cacheprovider -q "$@"
