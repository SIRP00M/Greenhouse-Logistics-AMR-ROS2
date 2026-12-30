"""Person detection on the PC's GPU. Needs requirements-yolo.txt."""
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from ultralytics import YOLO, settings

MODEL = Path(__file__).with_name("yolo11s.pt")  # downloaded by ultralytics on first use


def load(confidence=0.35, imgsz=640):
    """Returns detect(jpeg) -> ([[x1, y1, x2, y2, confidence], ...], infer_ms)."""
    settings.update({"sync": False})  # no usage analytics from this program
    model = YOLO(str(MODEL))
    device = 0 if torch.cuda.is_available() else "cpu"

    def detect(jpeg):
        image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        started = time.perf_counter()
        result = model.predict(image, imgsz=imgsz, classes=[0], conf=confidence, device=device, verbose=False)[0]
        boxes = [[*box, conf] for box, conf in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist())]
        return boxes, (time.perf_counter() - started) * 1000.0

    detect(cv2.imencode(".jpg", np.zeros((480, 640, 3), np.uint8))[1].tobytes())  # warm up the GPU
    return detect
