#!/usr/bin/env python3
"""Compare camera exposure settings for person detection in dim light (run on the Pi, detector stopped).

    python testbench/tools/lowlight_test.py [seconds-per-phase]

Stand in front of the camera and follow the STAND / WALK prompts. Saves annotated frames and results.csv
under ~/amr_bench/lowlight/<time>/. Camera controls are put back afterwards.
"""
import csv
import fcntl
import glob
import os
import struct
import sys
import time
from pathlib import Path

import cv2
from ultralytics import YOLO

AUTO_MODE, EXPOSURE, PRIORITY, GAIN = 0x009A0901, 0x009A0902, 0x009A0903, 0x00980913
MANUAL = 1
G, S = 0xC008561B, 0xC008561C
# name -> (priority, manual exposure in 100 us units or None for auto, gain or None)
SETTINGS = {
    "A_auto_15fps": (1, None, None),        # the Pi on its own today
    "B_auto_30fps": (0, None, None),        # while the PC helps
    "C_manual_1-60s_gain128": (0, 166, 128),
    "D_manual_1-30s_gain128": (0, 333, 128),
}


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
    device = sorted(glob.glob("/dev/v4l/by-id/*-video-index0"))[0]
    fd = os.open(device, os.O_RDWR)

    def control(cid, value=None):
        data = struct.pack("Ii", cid, value or 0)
        return struct.unpack("Ii", fcntl.ioctl(fd, G if value is None else S, data))[1]

    original = {cid: control(cid) for cid in (AUTO_MODE, EXPOSURE, PRIORITY, GAIN)}
    repo = Path(__file__).resolve().parents[2]
    model = YOLO(str(repo / "yolo11n_ncnn_model"), task="detect")
    out = Path.home() / "amr_bench" / "lowlight" / time.strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True)

    cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    cap.set(cv2.CAP_PROP_FPS, 30)
    rows = []
    try:
        model.predict(cap.read()[1], imgsz=320, verbose=False)  # load before the first prompt
        for name, (priority, exposure, gain) in SETTINGS.items():
            control(AUTO_MODE, MANUAL if exposure else original[AUTO_MODE])
            control(PRIORITY, priority)
            if exposure:
                control(EXPOSURE, exposure)
            control(GAIN, gain if gain is not None else original[GAIN])
            for phase in ("STAND", "WALK"):
                print(f"\n{name}: {phase} ({seconds:.0f} s) starting in 3...", flush=True)
                end = time.monotonic() + 3
                while time.monotonic() < end:  # keep reading so auto exposure settles
                    cap.read()
                print("GO", flush=True)
                start = time.monotonic()
                frames = tested = found = 0
                confidences, light = [], []
                next_detect, saved = start, False
                while time.monotonic() - start < seconds:
                    ok, frame = cap.read()
                    if not ok:
                        continue
                    frames += 1
                    if time.monotonic() < next_detect:
                        continue
                    next_detect = time.monotonic() + 1 / 11.0  # same rate as the robot
                    result = model.predict(frame, imgsz=320, classes=[0], conf=0.35, verbose=False)[0]
                    tested += 1
                    light.append(frame.mean())
                    if len(result.boxes):
                        found += 1
                        confidences.append(float(result.boxes.conf.max()))
                    if not saved and time.monotonic() - start > seconds / 2:
                        cv2.imwrite(str(out / f"{name}_{phase}.jpg"), result.plot())
                        saved = True
                rows.append({
                    "setting": name, "phase": phase,
                    "camera_fps": round(frames / seconds, 1),
                    "brightness_0_255": round(sum(light) / max(1, len(light))),
                    "frames_tested": tested,
                    "person_found_pct": round(100 * found / max(1, tested)),
                    "mean_confidence": round(sum(confidences) / len(confidences), 2) if confidences else 0,
                })
                print(rows[-1], flush=True)
    finally:
        control(AUTO_MODE, MANUAL)
        control(EXPOSURE, original[EXPOSURE])
        control(GAIN, original[GAIN])
        control(AUTO_MODE, original[AUTO_MODE])
        control(PRIORITY, original[PRIORITY])
        cap.release()
        os.close(fd)

    with open(out / "results.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
