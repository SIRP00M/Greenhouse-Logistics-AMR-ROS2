#!/usr/bin/env bash
# Phase 0 validation. Read-only except build/test artifacts inside the checkout.
set +e
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$HERE/../scripts/amr_env.sh"; REPO="$AMR_REPO"
echo "== versions"; lsb_release -ds; ros2 --version 2>&1 | head -1; python3 --version; colcon --help >/dev/null 2>&1 && echo colcon ok
echo "== ros pkgs"; ros2 pkg list | grep -E 'greenhouse|pico_motor|robot_odometry|sllidar'
echo "== executables"; for p in greenhouse_vision pico_motor_bridge robot_odometry greenhouse_obstacle_avoidance sllidar_ros2; do ros2 pkg executables $p; done
echo "== msg"; ros2 interface show greenhouse_vision_msgs/msg/PersonDetection | head -3
echo "== py imports"; python3 - <<'EOF'
import sys
for m in ["rclpy","serial","cv2","numpy","torch","ultralytics","ncnn","tf2_ros","nav_msgs.msg","greenhouse_vision_msgs.msg"]:
    try:
        mod=__import__(m,fromlist=["x"]); print("OK ",m,getattr(mod,"__version__",""))
    except Exception as e: print("FAIL",m,repr(e))
import torch; print("torch cuda available:",torch.cuda.is_available())
EOF
echo "== gpu"; nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
echo "== launch parse"; ros2 launch greenhouse_vision greenhouse_amr.launch.py --show-args 2>&1 | head -25
echo "== NCNN model smoke test (1 dummy frame, CPU)"
cd "$REPO" && python3 - <<'EOF'
import numpy as np, time
from ultralytics import YOLO
m=YOLO("yolo11n_ncnn_model", task="detect")
img=np.zeros((480,640,3),np.uint8)
m.predict(img,imgsz=320,verbose=False)
t=time.time(); r=m.predict(img,imgsz=320,verbose=False); print("inference ms (blank frame):",round((time.time()-t)*1000,1))
EOF
echo "== colcon test (lint only exists)"; cd "$REPO" && colcon test --base-paths src --event-handlers console_direct- 2>&1 | tail -5; colcon test-result --test-result-base build 2>&1 | tail -15
echo "== repo cleanliness"; cd "$REPO" && git status --short | head; git log -1 --format='%h %ad %s' --date=short
echo "== pip freeze (venv-local)"; pip list --local 2>/dev/null | grep -iE '^(torch|torchvision|ultralytics|ncnn|numpy|opencv|pytest|setuptools) '
echo "== disk"; df -h / | tail -1
echo DONE_VALIDATE
