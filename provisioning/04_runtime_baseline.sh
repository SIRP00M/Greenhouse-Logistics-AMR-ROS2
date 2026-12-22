#!/usr/bin/env bash
# Phase 1.0 baseline runtime evidence (read-only w.r.t. repo sources). Output -> docs/logs/04_runtime_baseline.log
set +e
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$HERE/../scripts/amr_env.sh"; REPO="$AMR_REPO"
OUT="${AMR_RESULTS:-$REPO/results}/provisioning"; mkdir -p "$OUT"
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_LOCALHOST_ONLY=1 ROS_DOMAIN_ID=77
echo "== 1 interpreter used by installed entry points"
for e in $REPO/install/*/lib/*/*; do [ -f "$e" ] && head -1 "$e" | grep -q '^#!' && echo "$(basename $e): $(head -1 $e)"; done | sort -u
echo "== 2 python identity (venv active) vs system"
python3 -c "import sys,numpy,cv2;print('venv',sys.executable,numpy.__version__,cv2.__version__)"
/usr/bin/python3 -c "import sys,numpy;print('system',sys.executable,numpy.__version__)"
/usr/bin/python3 -c "import cv2;print('system cv2',cv2.__version__)" 2>&1 | tail -1
echo "== 3 import every production module"
for m in greenhouse_vision.camera_stream greenhouse_vision.person_detector_node greenhouse_vision.person_follower_node greenhouse_vision.person_follower_lidar_node greenhouse_vision.person_follower_fusion_node greenhouse_obstacle_avoidance.obstacle_avoidance_node pico_motor_bridge.serial_bridge pico_motor_bridge.encoder_velocity robot_odometry.mecanum_odometry_node; do
  python3 -c "import $m" 2>&1 | tail -1 | sed "s|^|FAIL $m: |"; python3 -c "import $m" 2>/dev/null && echo "OK $m"; done
echo "== 4 numpy2 vs ROS C-extensions (rclpy msgs with arrays, cv2, tf2)"
python3 - <<'PY'
import numpy as np, rclpy
from sensor_msgs.msg import LaserScan, Image
from rclpy.serialization import serialize_message, deserialize_message
m=LaserScan(); m.ranges=[1.0]*720
assert len(deserialize_message(serialize_message(m),LaserScan).ranges)==720
im=Image(); im.data=np.zeros(10,np.uint8).tolist()
print("msg serialize ok; numpy",np.__version__)
import tf2_ros, cv2; print("tf2_ros ok; cv2 ok", cv2.__version__)
PY
echo "== 5 detector with hardcoded default path (expect graceful failure) and with override (expect camera failure, no hardware)"
timeout 20 ros2 run greenhouse_vision person_detector 2>&1 | tail -4
timeout 40 ros2 run greenhouse_vision person_detector --ros-args -p model_path:=$REPO/yolo11n_ncnn_model -p device:=/dev/video0 -p warmup_runs:=2 2>&1 | tail -6
echo "== 6 colcon test collection: venv vs system python"
cd $REPO
colcon test --base-paths src --packages-select pico_motor_bridge --event-handlers console_direct+ 2>&1 | grep -E "Ran|NO TESTS|pytest|passed|failed" | head -5
( deactivate; /usr/bin/python3 -m pytest src/pico_motor_bridge/test -q 2>&1 | tail -3 )
python3 -c "import pytest,sys;print('venv pytest',pytest.__version__)"; /usr/bin/python3 -c "import pytest;print('sys pytest',pytest.__version__)"
python3 -c "import colcon_core,sys;print('colcon in venv?',colcon_core.__file__)" 2>&1 | tail -1
echo "== 7 versions / provenance"
git -C $REPO rev-parse HEAD; git -C $AMR_DEPS/src/sllidar_ros2 log -1 --format='sllidar_ros2 %H %ad %s' --date=short
pip freeze --local > "$OUT/requirements.lock.txt"; wc -l "$OUT/requirements.lock.txt"
dpkg-query -W -f='${Package}=${Version}\n' 'ros-jazzy-ros-base' 'ros-jazzy-rosbag2' 'ros-dev-tools' > "$OUT/apt.versions.txt"; cat "$OUT/apt.versions.txt"
git -C $REPO status --short | wc -l
echo DONE
