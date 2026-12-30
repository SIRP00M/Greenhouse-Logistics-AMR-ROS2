#!/usr/bin/env bash
# Read-only health check. Publishes nothing, moves nothing. Exit 0 = no FAIL, 1 = at least one FAIL (WARN does not fail).
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$HERE/../../scripts/amr_env.sh"
fail=0; ok(){ echo "OK   $*"; }; warn(){ echo "WARN $*"; }; bad(){ echo "FAIL $*"; fail=1; }
echo "arch: $(uname -m)  kernel: $(uname -r)  repo: $AMR_REPO"
git -C "$AMR_REPO" describe --always --dirty 2>/dev/null | sed 's/^/revision: /'
find_dev() { python3 -c "from greenhouse_vision import devices; print(devices.find_$1())" 2>/dev/null; }   # same search as the launch
lidar="${AMR_LIDAR:-$(find_dev lidar)}"; camera="${AMR_CAMERA:-$(find_dev camera)}"
[ -c "$lidar" ] && ok "lidar port $lidar" || warn "lidar not found"
[ -c "${AMR_PICO:-/dev/ttyACM0}" ] && ok "pico port present" || warn "pico port missing"
[ -c "$camera" ] && ok "camera device $camera" || warn "no USB camera found"
if command -v vcgencmd >/dev/null; then
  t=$(vcgencmd get_throttled | cut -d= -f2); [ "$t" = "0x0" ] && ok "no throttling/undervoltage ($t)" || bad "throttled flags $t (power/thermal)"
  echo "     $(vcgencmd measure_temp) $(vcgencmd measure_clock arm)"
else warn "vcgencmd unavailable (not a Pi)"; fi
free -m | awk '/Swap/ {print "     swap used MB: " $3}'
for n in /pico_motor_bridge /person_follower_fusion /person_detector; do
  ros2 node list 2>/dev/null | grep -q "$n" && ok "node $n" || warn "node $n not running"
done
for t in /pico_status /camera_status /follower_status; do
  echo "     $t: $(timeout 4 ros2 topic echo --once $t 2>/dev/null | grep -E '^(level|message):' | tr '\n' ' ')"
done
exit $fail
