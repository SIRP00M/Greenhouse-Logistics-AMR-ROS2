#!/usr/bin/env bash
# Print the systemd unit rendered from amr.service.in. No privileges, no side effects.
# Overrides: AMR_USER (default $USER), AMR_REPO (default: this checkout), AMR_VENV, AMR_DEPS.
# Paths must not contain spaces.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
USER_NAME="${AMR_USER:-${USER:-$(id -un)}}"
HOME_DIR="$(getent passwd "$USER_NAME" | cut -d: -f6 || true)"
if [ -z "$HOME_DIR" ]; then if [ "$USER_NAME" = "$(id -un)" ]; then HOME_DIR="$HOME"; else HOME_DIR="/home/$USER_NAME"; fi; fi
REPO="${AMR_REPO:-$(cd "$HERE/../.." && pwd)}"
sed -e "s|@AMR_USER@|$USER_NAME|g" -e "s|@AMR_HOME@|$HOME_DIR|g" -e "s|@AMR_REPO@|$REPO|g" \
    -e "s|@AMR_VENV@|${AMR_VENV:-$HOME_DIR/amr_venv}|g" -e "s|@AMR_DEPS@|${AMR_DEPS:-$HOME_DIR/amr_deps}|g" "$HERE/amr.service.in"
