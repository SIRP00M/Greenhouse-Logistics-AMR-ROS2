#!/usr/bin/env bash
# flake8 + pep257 for the pico_motor_bridge package (the only package with ament lint tests).
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/../../scripts/amr_env.sh"
cd "$AMR_REPO/src/pico_motor_bridge" || exit 1
export PYTHONDONTWRITEBYTECODE=1
python -m pytest -p no:cacheprovider -q test/test_flake8.py test/test_pep257.py 2>&1 | grep -E "^\./|errors|[DEWFQ][0-9]{3}" | cut -c1-150 | sort | uniq -c | sort -rn | head -30
