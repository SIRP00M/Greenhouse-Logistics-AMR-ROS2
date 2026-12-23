# Sourced helper. amr_require_platform <aarch64|x86_64>: refuse (exit 3, before ANY mutation) anything but Ubuntu 24.04 on that CPU.
# Test hooks: AMR_OS_RELEASE (file in os-release format); `uname` is looked up on PATH.
amr_require_platform() {
  local want="$1" have rel="${AMR_OS_RELEASE:-/etc/os-release}" id ver
  have="$(uname -m)"
  [ -r "$rel" ] || { echo "ABORT: cannot read $rel (unsupported OS)" >&2; exit 3; }
  id="$(. "$rel"; echo "${ID:-}")"; ver="$(. "$rel"; echo "${VERSION_ID:-}")"
  [ "$id" = "ubuntu" ] && [ "$ver" = "24.04" ] || { echo "ABORT: unsupported OS '${id:-?} ${ver:-?}' (need Ubuntu 24.04). Nothing was changed." >&2; exit 3; }
  [ "$have" = "$want" ] || { echo "ABORT: unsupported CPU '$have' for this profile (need $want). Nothing was changed." >&2; exit 3; }
}
