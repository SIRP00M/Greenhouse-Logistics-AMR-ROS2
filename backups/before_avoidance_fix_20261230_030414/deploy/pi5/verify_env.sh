#!/usr/bin/env bash
# READ-ONLY environment verification (no install, no sudo, no hardware, no ROS nodes). Exit 0 = no FAIL, 1 = FAIL, 2 = usage.
#   verify_env.sh --profile pi5|dev [--with-tests]     (--with-tests: also require pytest, psutil, rosbag2 for the testbench)
# Always checks the interpreter of $AMR_VENV (default $HOME/amr_venv), never whatever `python` happens to be first on PATH.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
PROFILE=""; TESTS=()
if [ "${1:-}" = "--profile" ] && { [ $# -eq 2 ] || { [ $# -eq 3 ] && [ "$3" = "--with-tests" ]; }; }; then PROFILE="$2"; [ $# -eq 3 ] && TESTS=(--with-tests); fi
case "$PROFILE" in pi5|dev) ;; *) echo "usage: $0 --profile pi5|dev [--with-tests]" >&2; exit 2;; esac
# shellcheck disable=SC1091
. "$REPO/scripts/amr_env.sh"
SYSPY="${AMR_SYSTEM_PYTHON:-/usr/bin/python3}"; PY="$AMR_VENV/bin/python"
if [ ! -x "$PY" ]; then echo "FAIL venv: $PY not found (create it with scripts/install_python_deps.sh --profile $PROFILE --apply)"; exit 1; fi
sysver="$("$SYSPY" -c 'import sys;print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || { echo "FAIL system-python: $SYSPY unusable"; exit 1; }
echo "profile=$PROFILE venv=$AMR_VENV python=$("$PY" -c 'import sys;print(sys.version.split()[0])' 2>&1)"
rc=0
"$PY" "$REPO/scripts/amr_envcheck.py" verify --profile "$PROFILE" --venv "$AMR_VENV" --system-python-version "$sysver" "${TESTS[@]}" || rc=1
out="$("$PY" -m pip check 2>&1)"; prc=$?
printf '%s\n' "$out" | "$SYSPY" "$REPO/scripts/amr_envcheck.py" pipcheck --rc "$prc" --allow "$HERE/pip_check_known_issues.txt" || rc=1
exit $rc
