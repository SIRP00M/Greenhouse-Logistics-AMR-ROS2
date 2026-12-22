"""cv2.VideoCapture stand-in for camera replay (SIMULATED). Lets the ORIGINAL detector node run with no webcam,
without modifying production code: detector_harness.py swaps cv2.VideoCapture before importing the node."""
import os, time
import numpy as np


class ReplayCapture:
    _first_t0 = None            # process-wide clock for AMR_REPLAY_DEAD_AFTER_S
    """source: path to image (repeated), path to video (looped), or 'blank'. Env-configurable via AMR_REPLAY_*."""
    opened_backends = ("V4L2",)

    def __init__(self, *args, **kw):
        self.backend_gst = len(args) > 1 and args[1] == 256  # cv2.CAP_GSTREAMER
        self.src = os.environ.get("AMR_REPLAY_SOURCE", "blank")
        self.fps = float(os.environ.get("AMR_REPLAY_FPS", "30"))
        self.fail_after = float(os.environ.get("AMR_REPLAY_FAIL_AFTER_S", "0"))  # >0: camera "dies" after N s
        self.size = (int(os.environ.get("AMR_REPLAY_W", "640")), int(os.environ.get("AMR_REPLAY_H", "480")))
        self._t0 = time.monotonic(); self._next = self._t0
        if ReplayCapture._first_t0 is None:
            ReplayCapture._first_t0 = self._t0
        self.dead_after = float(os.environ.get("AMR_REPLAY_DEAD_AFTER_S", "0"))  # >0: unplugged for good after N s (reopen fails)
        self._vid = None; self._img = None
        import cv2
        self._cv2 = cv2
        if self.src.lower().endswith((".mp4", ".avi", ".mkv")):
            self._vid = cv2.VideoCapture(self.src)
        elif self.src != "blank":
            img = cv2.imread(self.src)
            if img is None:
                raise FileNotFoundError(self.src)
            self._img = cv2.resize(img, self.size)
        else:
            self._img = np.zeros((self.size[1], self.size[0], 3), np.uint8)

    def _unplugged(self):
        return self.dead_after > 0 and time.monotonic() - ReplayCapture._first_t0 > self.dead_after

    def isOpened(self):
        if self._unplugged():
            return False
        return not self.backend_gst            # emulate OpenCV built without GStreamer (as in pip wheels)

    def set(self, *a):
        return True

    def get(self, prop):
        c = self._cv2
        return {c.CAP_PROP_FRAME_WIDTH: self.size[0], c.CAP_PROP_FRAME_HEIGHT: self.size[1], c.CAP_PROP_FPS: self.fps,
                c.CAP_PROP_FOURCC: 0}.get(prop, 0.0)

    def read(self):
        self._next += 1.0 / self.fps
        time.sleep(max(0.0, self._next - time.monotonic()))
        if self._unplugged() or (self.fail_after and time.monotonic() - self._t0 > self.fail_after):
            return False, None
        if self._vid is not None:
            ok, f = self._vid.read()
            if not ok:
                self._vid.set(self._cv2.CAP_PROP_POS_FRAMES, 0); ok, f = self._vid.read()
            return ok, f
        return True, self._img.copy()

    def release(self):
        pass
