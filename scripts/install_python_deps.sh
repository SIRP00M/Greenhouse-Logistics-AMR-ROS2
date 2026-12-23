#!/usr/bin/env bash
# Create/extend the AMR python venv from requirements/<profile>.txt. REPEATABLE; never deletes or rewrites an existing venv.
#   --profile pi5|dev   pi5 = Raspberry Pi 5 (aarch64) ; dev = development PC (x86_64)
#   --plan (default)    print what would run, change nothing
#   --apply             execute, then run deploy/pi5/verify_env.sh
#   --with-test         ALSO install requirements/test.txt (pytest, psutil) for the testbench (dev already includes it)
#   --preflight-only    platform + existing-venv checks only (read-only)
# Venv: $AMR_VENV (default $HOME/amr_venv). An EXISTING venv that is incompatible (GUI OpenCV, CUDA, no system-site-packages, ...)
# is refused with exit 3 and left untouched: create a new one with a different AMR_VENV instead (docs/DEPENDENCIES.md).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; REPO="$(cd "$HERE/.." && pwd)"
# shellcheck disable=SC1091
. "$HERE/amr_platform.sh"
PROFILE=""; MODE=""; PRE=0; WITH_TEST=0
usage() { echo "usage: $0 --profile pi5|dev [--plan|--apply] [--with-test] [--preflight-only]" >&2; exit 2; }
while [ $# -gt 0 ]; do case "$1" in
  --profile) [ $# -ge 2 ] || usage; PROFILE="$2"; shift;;
  --plan|--apply) [ -z "$MODE" ] || [ "$MODE" = "$1" ] || { echo "ABORT: --plan and --apply are mutually exclusive" >&2; exit 2; }; MODE="$1";;
  --preflight-only) PRE=1;;
  --with-test) WITH_TEST=1;;
  *) usage;; esac; shift; done
MODE="${MODE:---plan}"
case "$PROFILE" in pi5) ARCH=aarch64;; dev) ARCH=x86_64;; *) usage;; esac
amr_require_platform "$ARCH"
VENV="${AMR_VENV:-$HOME/amr_venv}"; SYSPY="${AMR_SYSTEM_PYTHON:-/usr/bin/python3}"
[ -x "$SYSPY" ] || { echo "ABORT: system python $SYSPY not found (apt install python3 python3-venv)" >&2; exit 3; }
for f in torch-cpu.txt constraints-cpu.txt "constraints-$ARCH.txt" "$PROFILE.txt" test.txt; do [ -f "$REPO/requirements/$f" ] || { echo "ABORT: requirements/$f missing" >&2; exit 3; }; done
echo "profile=$PROFILE arch=$ARCH venv=$VENV"
"$SYSPY" "$REPO/scripts/amr_envcheck.py" preflight --venv "$VENV" || exit 3
[ "$PRE" = 1 ] && exit 0
run() { if [ "$MODE" = "--apply" ]; then echo "[run ] $*"; "$@"; else echo "[plan] $*"; fi; }
[ -e "$VENV/pyvenv.cfg" ] || run "$SYSPY" -m venv --system-site-packages "$VENV"
PY="$VENV/bin/python"
# 1) torch/torchvision ONLY from the dedicated CPU index; --isolated ignores pip.conf/PIP_* (no hidden extra index)
run "$PY" -m pip --isolated install --only-binary=:all: --no-deps --index-url https://download.pytorch.org/whl/cpu -r "$REPO/requirements/torch-cpu.txt"
# 2) everything else from PyPI under the constraint files (the +cpu pins can only be satisfied by step 1)
run "$PY" -m pip --isolated install --only-binary=:all: -r "$REPO/requirements/$PROFILE.txt"
VT=(); if [ "$WITH_TEST" = 1 ] || [ "$PROFILE" = dev ]; then VT=(--with-tests); fi
if [ "$WITH_TEST" = 1 ]; then run "$PY" -m pip --isolated install --only-binary=:all: -c "$REPO/requirements/constraints-cpu.txt" -c "$REPO/requirements/constraints-$ARCH.txt" -r "$REPO/requirements/test.txt"; fi
if [ "$MODE" = "--apply" ]; then bash "$REPO/deploy/pi5/verify_env.sh" --profile "$PROFILE" "${VT[@]}"; else echo "[plan] bash deploy/pi5/verify_env.sh --profile $PROFILE ${VT[*]}"; fi
