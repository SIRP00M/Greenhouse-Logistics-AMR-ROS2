#!/usr/bin/env bash
# Return the checkout to a known-good revision. Non-destructive: refuses to run on a dirty tree, never deletes anything.
# Usage: rollback.sh [--apply] [<git-ref>]   default ref: tag "runtime-known-good". Without --apply it only prints the plan.
# --apply stops amr.service first (sudo -n, never prompts). If the service is active and cannot be stopped the script
# ABORTS before touching the checkout. See docs/ROLLBACK.md for what a rollback does NOT restore.
# Pre-Phase-1.5 legacy code: use commit fd5cad3 (git history is the snapshot).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; REPO="${AMR_REPO:-$(cd "$HERE/../.." && pwd)}"
SERVICE="${AMR_SERVICE:-amr.service}"
APPLY=0; [ "${1:-}" = "--apply" ] && { APPLY=1; shift; }
REF="${1:-runtime-known-good}"
git -C "$REPO" rev-parse --verify -q "$REF^{commit}" >/dev/null || { echo "unknown ref: $REF"; exit 1; }
if [ -n "$(git -C "$REPO" status --porcelain)" ]; then echo "working tree is dirty: commit or stash first (nothing changed)"; exit 1; fi
echo "current: $(git -C "$REPO" describe --always)   target: $REF ($(git -C "$REPO" rev-parse --short "$REF^{commit}"))"
if [ "$APPLY" = 0 ]; then echo "[plan] sudo -n systemctl stop $SERVICE; git checkout --detach $REF; python -m colcon build --symlink-install --base-paths src"; exit 0; fi

if systemctl cat "$SERVICE" >/dev/null 2>&1 && systemctl is-active --quiet "$SERVICE"; then
  if ! sudo -n systemctl stop "$SERVICE"; then echo "ABORT: could not stop $SERVICE (sudo -n failed); checkout NOT changed"; exit 1; fi
  if systemctl is-active --quiet "$SERVICE"; then echo "ABORT: $SERVICE still active after stop; checkout NOT changed"; exit 1; fi
  echo "$SERVICE stopped"
else
  echo "$SERVICE not installed or not active: nothing to stop"
fi
git -C "$REPO" checkout --detach "$REF"
echo "Rebuild REQUIRED: . $REPO/scripts/amr_env.sh && cd $REPO && python -m colcon build --symlink-install --base-paths src"
echo "The service is NOT restarted. Restart it yourself after rebuilding and checking deploy/pi5/health_check.sh"
