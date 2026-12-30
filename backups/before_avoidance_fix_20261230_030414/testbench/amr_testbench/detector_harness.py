"""Run the ORIGINAL person_detector node with a replayed camera. No production file is modified.
Usage: python -m amr_testbench.detector_harness --ros-args -p model_path:=... -p warmup_runs:=3
Env: AMR_REPLAY_SOURCE (image|video|blank), AMR_REPLAY_FPS, AMR_REPLAY_FAIL_AFTER_S."""
import sys
import cv2
from .replay_camera import ReplayCapture

cv2.VideoCapture = ReplayCapture
from greenhouse_vision.person_detector_node import main  # noqa: E402

if __name__ == "__main__":
    main(sys.argv)
