#!/usr/bin/env python3
"""Latest-frame camera capture with health diagnostics and bounded recovery.

Design (unchanged from the original): a dedicated thread reads the camera and keeps ONLY the latest
frame (no Python queue, nothing accumulates). Backend order: OpenCV+GStreamer, then V4L2 (MJPG).

Added for production stabilisation (Phase 1.5):
  * explicit state machine: OPENING -> OK -> RECOVERING -> FAILED (and back to OK on recovery)
  * bounded recovery after capture failure / unplug: exponential back-off between re-open attempts,
    never a busy loop; attempts are bounded when `max_recovery_attempts` > 0
  * status() snapshot for diagnostics (state, frame age, failure counters, reconnect count)
  * frame freshness helper so consumers never process an old image as if it were new
"""

import os
import struct
import subprocess
import threading
import time
from collections import deque

import cv2

from .devices import AUTO, find_camera


class CameraState:
    OPENING = "OPENING"
    OK = "OK"
    RECOVERING = "RECOVERING"
    FAILED = "FAILED"


# V4L2 "auto exposure may lower the frame rate" (UVC webcams) and the ioctls that get / set a control
EXPOSURE_AUTO_PRIORITY = 0x009A0903
VIDIOC_G_CTRL = 0xC008561B
VIDIOC_S_CTRL = 0xC008561C


class LatestFrameCamera:

    def __init__(
        self,
        device: str = AUTO,
        width: int = 640,
        height: int = 480,
        fps: int = 30,
        max_consecutive_failures: int = 30,
        retry_initial_s: float = 0.5,
        retry_max_s: float = 5.0,
        max_recovery_attempts: int = 0,
    ) -> None:

        self.configured_device = device
        self.device = device
        self.width = width
        self.height = height
        self.fps = fps

        self.max_consecutive_failures = max(1, int(max_consecutive_failures))
        self.retry_initial_s = float(retry_initial_s)
        self.retry_max_s = float(retry_max_s)
        # 0 = keep retrying forever (with back-off); >0 = give up after N consecutive attempts
        self.max_recovery_attempts = int(max_recovery_attempts)

        self.cap = None
        self.thread = None

        self.stop_event = threading.Event()
        self.lock = threading.Lock()

        self.latest_frame = None
        self.latest_timestamp = 0.0
        self.latest_sequence = 0

        self.capture_timestamps = deque(maxlen=120)

        self.read_failures = 0
        self.total_read_failures = 0
        self.reconnect_count = 0
        self.recovery_attempts = 0
        self.error = None
        self.last_error_text = ""

        self.backend = None
        self.state = CameraState.OPENING

        self.full_frame_rate = False
        self._saved_priority = None

    # ========================================================
    # Camera controls
    # ========================================================

    def _disable_dynamic_framerate(self) -> None:
        """Stop the camera from dropping 30 -> 15 FPS when auto exposure kicks in.

        Missing v4l2-ctl or an unsupported control only produces a warning.
        """

        command = [
            "v4l2-ctl",
            f"--device={self.device}",
            "--set-ctrl=exposure_dynamic_framerate=0",
        ]

        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )

            if result.returncode != 0:
                print(
                    "[CAMERA WARNING] "
                    "Cannot disable dynamic framerate:",
                    result.stderr.strip(),
                )

        except (FileNotFoundError, subprocess.TimeoutExpired) as error:
            print(
                "[CAMERA WARNING] "
                "v4l2 control failed:",
                error,
            )

    def _control(self, value=None) -> int:
        """Read (value=None) or write the exposure priority control. Needs no v4l2-ctl."""

        import fcntl  # Linux only

        fd = os.open(self.device, os.O_RDWR)
        try:
            request = VIDIOC_G_CTRL if value is None else VIDIOC_S_CTRL
            data = struct.pack("Ii", EXPOSURE_AUTO_PRIORITY, value or 0)
            return struct.unpack("Ii", fcntl.ioctl(fd, request, data))[1]
        finally:
            os.close(fd)

    def set_full_frame_rate(self, full: bool) -> None:
        """True: keep the configured FPS in dim light (darker image). False: put back what was there."""

        if full == self.full_frame_rate:
            return

        self.full_frame_rate = full

        try:
            if full:
                self._saved_priority = self._control()
                self._control(0)
            elif self._saved_priority is not None:
                self._control(self._saved_priority)
        except (OSError, ImportError) as error:
            print("[CAMERA WARNING] cannot change the frame rate control:", error)

    # ========================================================
    # Open camera
    # ========================================================

    def _open(self) -> None:
        """Open the capture device. Raises RuntimeError if it cannot be opened."""

        # Searched on every (re)open: the camera may come back on another port
        if self.configured_device == AUTO:
            self.device = find_camera()

        # GStreamer pipeline (used only when OpenCV was built with GStreamer)
        self.pipeline = (
            f"v4l2src device={self.device} ! "
            f"image/jpeg,width={self.width},height={self.height},"
            f"framerate={self.fps}/1 ! "
            "queue max-size-buffers=2 max-size-bytes=0 "
            "max-size-time=0 leaky=downstream ! "
            "jpegdec ! "
            "videoconvert ! "
            "video/x-raw,format=BGR ! "
            "queue max-size-buffers=1 max-size-bytes=0 "
            "max-size-time=0 leaky=downstream ! "
            "appsink drop=true max-buffers=1 sync=false"
        )

        self._disable_dynamic_framerate()

        if self.full_frame_rate:  # reopened while the PC is helping
            try:
                self._control(0)
            except (OSError, ImportError):
                pass

        print("[CAMERA] Trying GStreamer backend...")

        self.cap = cv2.VideoCapture(
            self.pipeline,
            cv2.CAP_GSTREAMER,
        )

        if self.cap.isOpened():
            self.backend = "GStreamer"
            print("[CAMERA] Opened successfully using GStreamer")
            return

        print(
            "[CAMERA WARNING] "
            "OpenCV GStreamer backend unavailable "
            "or failed to open camera."
        )

        if self.cap is not None:
            self.cap.release()

        print("[CAMERA] Falling back to V4L2...")

        self.cap = cv2.VideoCapture(
            self.device,
            cv2.CAP_V4L2,
        )

        if not self.cap.isOpened():
            self.cap.release()
            self.cap = None
            raise RuntimeError(
                f"Cannot open camera {self.device} "
                "using GStreamer or V4L2"
            )

        # Request MJPEG (USB webcams deliver 640x480@30 only in MJPG)
        self.cap.set(
            cv2.CAP_PROP_FOURCC,
            cv2.VideoWriter_fourcc("M", "J", "P", "G"),
        )
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self.cap.set(cv2.CAP_PROP_FPS, self.fps)

        # Keep the driver queue at one frame to minimise latency
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        self.backend = "V4L2"

        actual_fourcc = int(self.cap.get(cv2.CAP_PROP_FOURCC))
        fourcc_text = "".join(
            chr((actual_fourcc >> (8 * i)) & 0xFF) for i in range(4)
        )

        print(
            "[CAMERA] V4L2 opened: "
            f"device={self.device} "
            f"resolution={int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))}"
            f"x{int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))} "
            f"fps={self.cap.get(cv2.CAP_PROP_FPS):.2f} "
            f"FOURCC={fourcc_text}"
        )

    def start(self) -> None:
        """Open the camera and start the capture thread (raises if the first open fails)."""

        self.state = CameraState.OPENING
        self._open()

        self.stop_event.clear()
        self.error = None
        self.read_failures = 0
        self.state = CameraState.OK

        self.thread = threading.Thread(
            target=self._capture_loop,
            name="greenhouse-camera-capture",
            daemon=True,
        )
        self.thread.start()

        print(f"[CAMERA] Capture thread started using {self.backend}")

    # ========================================================
    # Capture loop (with bounded recovery)
    # ========================================================

    def _release_quietly(self) -> None:
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

    def _recover(self) -> bool:
        """Re-open the camera with exponential back-off. Returns False when giving up / stopping."""

        self.state = CameraState.RECOVERING
        self._release_quietly()

        delay = self.retry_initial_s
        attempts = 0

        while not self.stop_event.is_set():
            attempts += 1
            self.recovery_attempts += 1

            # Interruptible wait: never a busy loop, and shutdown is not delayed
            if self.stop_event.wait(delay):
                return False

            try:
                self._open()
            except Exception as error:
                self.last_error_text = str(error)
                print(
                    f"[CAMERA WARNING] recovery attempt {attempts} failed: {error}"
                )

                if (
                    self.max_recovery_attempts > 0
                    and attempts >= self.max_recovery_attempts
                ):
                    self.state = CameraState.FAILED
                    self.error = RuntimeError(
                        f"Camera recovery gave up after {attempts} attempts"
                    )
                    return False

                delay = min(delay * 2.0, self.retry_max_s)
                continue

            self.reconnect_count += 1
            self.read_failures = 0
            self.state = CameraState.OK
            print("[CAMERA] Recovered")
            return True

        return False

    def _capture_loop(self) -> None:

        while not self.stop_event.is_set():

            if self.cap is None:
                if not self._recover():
                    break
                continue

            ok, frame = self.cap.read()

            timestamp = time.perf_counter()

            if not ok or frame is None:

                self.read_failures += 1
                self.total_read_failures += 1

                if self.read_failures >= self.max_consecutive_failures:
                    self.last_error_text = (
                        f"{self.read_failures} consecutive failed reads"
                    )
                    if not self._recover():
                        break
                    continue

                # Bounded, growing pause (10 ms .. 100 ms): no busy loop on a dead device
                self.stop_event.wait(min(0.1, 0.01 * self.read_failures))
                continue

            self.read_failures = 0

            with self.lock:
                self.latest_frame = frame
                self.latest_timestamp = timestamp
                self.latest_sequence += 1
                self.capture_timestamps.append(timestamp)

        if self.state != CameraState.FAILED and not self.stop_event.is_set():
            self.state = CameraState.FAILED

    # ========================================================
    # Latest frame
    # ========================================================

    def get_latest(self):
        """(sequence, capture_timestamp, frame) of the newest frame, or None."""

        with self.lock:

            if self.latest_frame is None:
                return None

            return (
                self.latest_sequence,
                self.latest_timestamp,
                self.latest_frame,
            )

    def frame_age_s(self) -> float:
        """Seconds since the newest frame was captured (inf if none yet)."""

        with self.lock:
            if self.latest_frame is None:
                return float("inf")
            return time.perf_counter() - self.latest_timestamp

    def status(self) -> dict:
        """Diagnostic snapshot (cheap, thread-safe enough for 1 Hz reporting)."""

        return {
            "state": self.state,
            "backend": self.backend or "none",
            "frame_age_s": self.frame_age_s(),
            "consecutive_failures": self.read_failures,
            "total_read_failures": self.total_read_failures,
            "reconnect_count": self.reconnect_count,
            "recovery_attempts": self.recovery_attempts,
            "capture_fps": self.get_capture_fps(),
            "last_error": self.last_error_text,
        }

    # ========================================================
    # Wait for camera
    # ========================================================

    def wait_for_first_frame(
        self,
        timeout: float = 5.0,
    ):

        deadline = time.perf_counter() + timeout

        while time.perf_counter() < deadline:

            latest = self.get_latest()

            if latest is not None:
                return latest

            if self.error is not None:
                raise self.error

            time.sleep(0.01)

        raise TimeoutError(
            "Timed out waiting for first camera frame"
        )

    # ========================================================
    # Capture FPS
    # ========================================================

    def get_capture_fps(self) -> float:

        with self.lock:
            timestamps = list(self.capture_timestamps)

        if len(timestamps) < 2:
            return 0.0

        elapsed = timestamps[-1] - timestamps[0]

        if elapsed <= 0:
            return 0.0

        return (len(timestamps) - 1) / elapsed

    # ========================================================
    # Shutdown
    # ========================================================

    def stop(self) -> None:

        self.stop_event.set()

        if self.thread is not None:
            self.thread.join(timeout=2.0)
            self.thread = None

        self.set_full_frame_rate(False)
        self._release_quietly()

        print("[CAMERA] Stopped")
