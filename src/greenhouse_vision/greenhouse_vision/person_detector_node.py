#!/usr/bin/env python3

# ต้องกำหนดก่อนโหลด OpenCV และ NCNN
import math
import os

os.environ.setdefault("OMP_NUM_THREADS", "3")
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
os.environ.setdefault("GOMP_CPU_AFFINITY", "1 2 3")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from diagnostic_msgs.msg import DiagnosticStatus, KeyValue
from geometry_msgs.msg import Twist
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from nav_msgs.msg import OccupancyGrid
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Empty, Float32, String
from tf2_ros import Buffer, TransformException, TransformListener
from ultralytics import YOLO

from greenhouse_vision_msgs.msg import PersonDetection

from .camera_stream import CameraState, LatestFrameCamera
from .lidar_sectors import polar_bins
from .map_link import MapCache
from .remote_link import RemoteLink
from .safe_run import run_node
from .target_lock import RELOCK_WAIT_S, TargetLock


cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)

# While the PC detects, the loop only publishes its results, so it can follow the camera rate.
REMOTE_POLL_HZ = 60.0
# Stay at full camera rate this long after the PC goes quiet, so short Wi-Fi gaps do not toggle it.
PC_HOLD_S = 5.0

MODEL_DIR_NAME = "yolo11n_ncnn_model"


def resolve_model_path(configured: str, module_file: str = __file__):
    """Find the NCNN model directory without any hardcoded absolute path.

    Order: ROS parameter -> $AMR_MODEL_PATH -> walk up from this source file (repo checkout or
    workspace install) -> current directory -> ~/amr_models -> /opt/amr/models.
    Returns (path or None, list of candidates that were checked).
    """

    candidates = []

    if configured:
        candidates.append(Path(configured).expanduser())

    env_path = os.environ.get("AMR_MODEL_PATH")
    if env_path:
        candidates.append(Path(env_path).expanduser())

    for parent in Path(module_file).resolve().parents:
        candidates.append(parent / MODEL_DIR_NAME)

    candidates.append(Path.cwd() / MODEL_DIR_NAME)
    candidates.append(Path.home() / "amr_models" / MODEL_DIR_NAME)
    candidates.append(Path("/opt/amr/models") / MODEL_DIR_NAME)

    # An explicitly configured path must be honoured or fail loudly (no silent fallback).
    if configured:
        explicit = candidates[0]
        return (explicit if explicit.exists() else None), [str(explicit)]

    for candidate in candidates:
        if (candidate / "model.ncnn.param").exists():
            return candidate, [str(c) for c in candidates]

    return None, [str(c) for c in candidates]


class PersonDetectorNode(Node):

    def __init__(self) -> None:
        super().__init__("person_detector")

        # Empty = auto-resolve (see resolve_model_path); set explicitly to override.
        self.declare_parameter("model_path", "")
        # "auto" = the first USB camera, whatever port it is plugged into
        self.declare_parameter("device", "auto")
        self.declare_parameter("width", 640)
        self.declare_parameter("height", 480)
        self.declare_parameter("camera_fps", 30)

        self.declare_parameter("imgsz", 320)
        self.declare_parameter("confidence", 0.35)
        self.declare_parameter("target_fps", 10.0)
        self.declare_parameter("warmup_runs", 60)

        self.declare_parameter(
            "target_strategy",
            "locked",
        )
        self.declare_parameter(
            "log_interval_sec",
            2.0,
        )

        # 0 = library default (min(8, available cores)); >0 limits NCNN worker threads so the
        # control/bridge/LiDAR processes keep CPU headroom. Tune on the target hardware.
        self.declare_parameter("inference_threads", 0)

        # Frames older than this are skipped instead of being processed as "current".
        self.declare_parameter("frame_max_age_ms", 500.0)

        # Camera recovery (bounded exponential back-off, never a busy loop)
        self.declare_parameter("camera_retry_initial_s", 0.5)
        self.declare_parameter("camera_retry_max_s", 5.0)
        self.declare_parameter("camera_max_recovery_attempts", 0)

        # True: exit (non-zero) when the camera is declared FAILED so a supervisor can restart us.
        self.declare_parameter("exit_on_camera_failure", False)

        self.model_path = str(
            self.get_parameter("model_path").value
        )
        self.device = str(
            self.get_parameter("device").value
        )
        self.width = int(
            self.get_parameter("width").value
        )
        self.height = int(
            self.get_parameter("height").value
        )
        self.camera_fps = int(
            self.get_parameter("camera_fps").value
        )

        self.imgsz = int(
            self.get_parameter("imgsz").value
        )
        self.confidence = float(
            self.get_parameter("confidence").value
        )
        self.target_fps = float(
            self.get_parameter("target_fps").value
        )
        self.warmup_runs = int(
            self.get_parameter("warmup_runs").value
        )

        self.target_strategy = str(
            self.get_parameter("target_strategy").value
        )
        self.log_interval_sec = float(
            self.get_parameter("log_interval_sec").value
        )
        self.inference_threads = int(
            self.get_parameter("inference_threads").value
        )
        self.frame_max_age_ms = float(
            self.get_parameter("frame_max_age_ms").value
        )
        self.exit_on_camera_failure = bool(
            self.get_parameter("exit_on_camera_failure").value
        )

        if self.target_fps <= 0:
            raise ValueError("target_fps must be greater than zero")

        if self.target_strategy not in {
            "locked",
            "largest",
            "highest_confidence",
        }:
            raise ValueError(
                "target_strategy must be 'locked', 'largest' "
                "or 'highest_confidence'"
            )

        resolved, checked = resolve_model_path(self.model_path)

        if resolved is None:
            raise FileNotFoundError(
                "Model not found. Checked: " + ", ".join(checked)
            )

        self.model_path = str(resolved)

        # Only the newest detection matters to the follower; keep the queue short.
        self.publisher = self.create_publisher(
            PersonDetection,
            "/person_detection",
            2,
        )

        self.status_pub = self.create_publisher(
            DiagnosticStatus,
            "/camera_status",
            1,
        )

        self.stale_frames_skipped = 0
        self.camera_failed = False

        # "locked": keep the first person; publish on /follow_reset to choose again.
        self.lock = TargetLock()
        self.follow = {}
        self.create_subscription(Empty, "/follow_reset", lambda _: self.reset_target(), 1)

        self.camera = LatestFrameCamera(
            device=self.device,
            width=self.width,
            height=self.height,
            fps=self.camera_fps,
            retry_initial_s=float(
                self.get_parameter("camera_retry_initial_s").value
            ),
            retry_max_s=float(
                self.get_parameter("camera_retry_max_s").value
            ),
            max_recovery_attempts=int(
                self.get_parameter("camera_max_recovery_attempts").value
            ),
        )

        self.get_logger().info(
            "Starting latest-frame camera..."
        )

        self.camera.start()

        _, _, first_frame = self.camera.wait_for_first_frame(
            timeout=5.0
        )

        actual_height, actual_width = first_frame.shape[:2]

        self.get_logger().info(
            f"First camera frame: "
            f"{actual_width}x{actual_height}"
        )

        self.get_logger().info(
            f"Loading NCNN model: {self.model_path}"
        )

        self.model = YOLO(
            self.model_path,
            task="detect",
        )

        self.get_logger().info(
            f"Warming up model for {self.warmup_runs} runs..."
        )

        for _ in range(self.warmup_runs):
            self.model.predict(
                source=first_frame,
                imgsz=self.imgsz,
                classes=[0],
                conf=self.confidence,
                verbose=False,
            )

        self.get_logger().info(
            "Model warm-up completed"
        )

        self._apply_inference_threads()

        self.last_processed_sequence = -1
        self.detector_timestamps = deque(maxlen=50)

        self.last_log_time = time.perf_counter()

        # Optional PC offload: only with a pairing code (>= 8 chars) in $AMR_TOKEN.
        self.detector_source = "pi"
        self.last_pc_time = float("-inf")
        self.remote = None
        token = os.environ.get("AMR_TOKEN", "")
        if len(token) >= 8:
            self.remote = RemoteLink(
                token,
                self.camera.get_latest,
                lambda image: cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes(),
                status=self._follow_status,
                reset=self.reset_target,
                map_reply=lambda have_seq: self.map_cache.reply(have_seq, self._map_pose()),
            )
            # The SLAM map and where the robot is on it (only while mapping.launch.py runs).
            self.map_cache = MapCache()
            self.tf_buffer = Buffer()
            self.tf_listener = TransformListener(self.tf_buffer, self)
            self.create_subscription(OccupancyGrid, "/map", self.map_cache.update,
                                     QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
            # Read-only copies of what the follower decides, for the PC screen.
            self.create_subscription(String, "/follow_state", lambda m: self._note("state", m.data), 1)
            self.create_subscription(Float32, "/person_distance", lambda m: self._note("distance", m.data), 1)
            self.create_subscription(
                Twist, "/cmd_vel",
                lambda m: self._note("cmd", [m.linear.x, m.linear.y, m.angular.z]), 1,
            )
            self.declare_parameter("lidar_angle_offset_deg", 180.0)
            offset = math.radians(float(self.get_parameter("lidar_angle_offset_deg").value))
            self.create_subscription(
                LaserScan, "/scan",
                lambda m: self._note("scan", polar_bins(m, offset)), qos_profile_sensor_data,
            )
            self.get_logger().info(f"PC detection link on port {self.remote.start()}")

        self.detection_stop_event = threading.Event()

        self.detection_thread = threading.Thread(
            target=self._detection_loop,
            name="person-detection-worker",
            daemon=True,
        )

        self.detection_thread.start()

        self.create_timer(1.0, self._publish_status)

        self.get_logger().info(
            "Person detector started: "
            f"camera={self.width}x{self.height}"
            f"@{self.camera_fps}FPS, "
            f"YOLO={self.imgsz}, "
            f"target={self.target_fps:.1f}FPS"
        )

    def _apply_inference_threads(self) -> None:
        """Limit NCNN worker threads when configured (0 = leave the library default)."""

        net = None
        predictor = getattr(self.model, "predictor", None)
        backend = getattr(predictor, "model", None)

        for path in ("net", "backend.net"):
            obj = backend
            try:
                for part in path.split("."):
                    obj = getattr(obj, part)
                net = obj
                break
            except AttributeError:
                continue

        if net is None:
            self.get_logger().warning(
                "Could not access NCNN net; inference thread count unchanged"
            )
            return

        before = int(net.opt.num_threads)

        if self.inference_threads > 0:
            net.opt.num_threads = self.inference_threads

        self.get_logger().info(
            f"NCNN threads: {before} (library default) -> "
            f"{int(net.opt.num_threads)} (active)"
        )

    def _publish_status(self) -> None:
        """1 Hz camera / detector health, independent of the detection thread."""

        camera = self.camera.status()

        status = DiagnosticStatus()
        status.name = "person_detector/camera"
        status.hardware_id = self.camera.device

        if camera["state"] == CameraState.OK and camera["frame_age_s"] < 1.0:
            status.level = DiagnosticStatus.OK
            status.message = "camera ok"
        elif camera["state"] == CameraState.FAILED:
            status.level = DiagnosticStatus.ERROR
            status.message = "camera failed"
        else:
            status.level = DiagnosticStatus.ERROR
            status.message = f"camera {camera['state'].lower()}"

        for key, value in camera.items():
            status.values.append(KeyValue(key=key, value=str(value)))

        status.values.append(KeyValue(key="detector_source", value=self.detector_source))

        status.values.append(
            KeyValue(
                key="stale_frames_skipped",
                value=str(self.stale_frames_skipped),
            )
        )

        self.status_pub.publish(status)

        if (
            camera["state"] == CameraState.FAILED
            and self.exit_on_camera_failure
            and not self.camera_failed
        ):
            self.camera_failed = True
            self.get_logger().error(
                "Camera FAILED and exit_on_camera_failure=true: shutting down"
            )
            self.detection_stop_event.set()
            raise SystemExit(2)

    def _detection_loop(self) -> None:
        """
        รัน Person Detection ด้วยจังหวะเวลาของตัวเอง

        ไม่ใช้ ROS timer callback สำหรับงาน inference
        เพื่อไม่ให้ executor jitter ลดอัตรา Publish
        """

        next_detection_time = time.perf_counter()

        while (
            not self.detection_stop_event.is_set()
            and rclpy.ok()
        ):
            now = time.perf_counter()

            if now < next_detection_time:
                self.detection_stop_event.wait(
                    timeout=next_detection_time - now
                )
                continue

            try:
                self.detect_once()

            except Exception as error:
                self.get_logger().error(
                    f"Detection worker error: {error}"
                )

                self.detection_stop_event.wait(timeout=0.1)

            next_detection_time += 1.0 / (
                REMOTE_POLL_HZ if self.detector_source == "pc" else self.target_fps
            )

            after_detection = time.perf_counter()

            # ถ้า inference ใช้เวลานานจนเลยรอบ
            # ให้กลับมาใช้เวลาปัจจุบัน ไม่สะสมงานย้อนหลัง
            if next_detection_time < after_detection:
                next_detection_time = after_detection

    def _calculate_detector_fps(self) -> float:
        if len(self.detector_timestamps) < 2:
            return 0.0

        elapsed = (
            self.detector_timestamps[-1]
            - self.detector_timestamps[0]
        )

        if elapsed <= 0:
            return 0.0

        return (
            len(self.detector_timestamps) - 1
        ) / elapsed

    def _select_target(
        self,
        xyxy: np.ndarray,
        confidences: np.ndarray,
    ) -> int:
        if self.target_strategy == "highest_confidence":
            return int(np.argmax(confidences))

        widths = xyxy[:, 2] - xyxy[:, 0]
        heights = xyxy[:, 3] - xyxy[:, 1]
        areas = widths * heights

        return int(np.argmax(areas))

    def _map_pose(self):
        """[x, y, yaw] of the robot on the map, or None."""
        try:
            t = self.tf_buffer.lookup_transform("map", "base_link", rclpy.time.Time()).transform
        except TransformException:
            return None
        yaw = 2.0 * math.atan2(t.rotation.z, t.rotation.w)
        return [round(t.translation.x, 3), round(t.translation.y, 3), round(yaw, 3)]

    def _note(self, key: str, value) -> None:
        self.follow[key] = (value, time.monotonic())

    def _follow_status(self) -> dict:
        """Follower values newer than one second (NaN / inf left out)."""
        now = time.monotonic()
        return {
            key: value for key, (value, stamp) in list(self.follow.items())
            if now - stamp < 1.0 and (isinstance(value, str) or np.all(np.isfinite(value)))
        }

    def reset_target(self) -> None:
        self.lock.reset(time.monotonic() + RELOCK_WAIT_S)
        self.get_logger().info(f"Target forgotten: locking a new person in {RELOCK_WAIT_S:.0f} s")

    def _set_source(self, source: str) -> None:
        if source != self.detector_source:
            self.detector_source = source
            self.get_logger().info(f"Person detection now runs on: {source}")

    def detect_once(self) -> None:
        if self.remote is not None:
            remote = self.remote.poll()

            if remote is not None:
                self.last_pc_time = time.perf_counter()

            # Full camera rate only while the PC helps; alone, the camera behaves as before.
            self.camera.set_full_frame_rate(time.perf_counter() - self.last_pc_time < PC_HOLD_S)

            if remote is not None:
                self._set_source("pc")

                if remote is not False:
                    self._publish_remote(remote)

                return

            self._set_source("pi")

        latest = self.camera.get_latest()

        if latest is None:
            return

        sequence, capture_timestamp, frame = latest

        if sequence == self.last_processed_sequence:
            return

        if (
            time.perf_counter() - capture_timestamp
        ) * 1000.0 > self.frame_max_age_ms:
            # Old image (e.g. capture stalled): never report it as a current detection.
            self.stale_frames_skipped += 1
            return

        self.last_processed_sequence = sequence

        inference_start = time.perf_counter()

        frame_age_ms = (
            inference_start - capture_timestamp
        ) * 1000.0

        result = self.model.predict(
            source=frame,
            imgsz=self.imgsz,
            classes=[0],
            conf=self.confidence,
            verbose=False,
        )[0]

        inference_end = time.perf_counter()

        inference_ms = (
            inference_end - inference_start
        ) * 1000.0

        end_to_end_ms = (
            inference_end - capture_timestamp
        ) * 1000.0

        frame_height, frame_width = frame.shape[:2]
        xyxy = confidences = ()

        if result.boxes is not None and len(result.boxes) > 0:
            xyxy = result.boxes.xyxy.cpu().numpy()
            confidences = result.boxes.conf.cpu().numpy()

        self._publish_detection(
            frame, xyxy, confidences,
            frame_age_ms, inference_ms, end_to_end_ms,
        )

    def _publish_remote(self, remote: dict) -> None:
        boxes = np.array(remote["boxes"], dtype=float).reshape(-1, 5)
        boxes = boxes[boxes[:, 4] >= self.confidence]
        age_ms = (time.perf_counter() - remote["captured"]) * 1000.0

        self._publish_detection(
            remote["image"], boxes[:, :4], boxes[:, 4],
            max(0.0, age_ms - remote["infer_ms"]), remote["infer_ms"], age_ms,
        )

    def _publish_detection(
        self, frame, xyxy, confidences,
        frame_age_ms, inference_ms, end_to_end_ms,
    ) -> None:
        frame_height, frame_width = frame.shape[:2]
        self.detector_timestamps.append(time.perf_counter())
        detector_fps = self._calculate_detector_fps()

        message = PersonDetection()

        message.stamp = self.get_clock().now().to_msg()
        message.detected = False
        message.person_count = 0

        message.confidence = 0.0

        message.x_min = 0
        message.y_min = 0
        message.x_max = 0
        message.y_max = 0

        message.center_x = 0.0
        message.center_y = 0.0

        message.horizontal_error = 0.0
        message.area_ratio = 0.0

        message.frame_width = frame_width
        message.frame_height = frame_height

        message.detector_fps = float(detector_fps)
        message.frame_age_ms = float(frame_age_ms)
        message.inference_ms = float(inference_ms)
        message.end_to_end_ms = float(end_to_end_ms)

        if len(xyxy) > 0:
            message.person_count = int(len(xyxy))


        if self.target_strategy == "locked":
            was_locked = self.lock.locked
            target_index = self.lock.select(frame, xyxy, confidences, time.monotonic())

            if self.lock.locked and not was_locked:
                self.get_logger().info("Target locked")
        else:
            target_index = self._select_target(xyxy, confidences) if len(xyxy) > 0 else None

        wait = self.lock.waiting(time.monotonic())
        self._note("locked", "yes" if self.lock.locked else "wait" if wait else "no")
        self._note("lock_wait", wait)

        if target_index is not None:
            x_min, y_min, x_max, y_max = xyxy[
                target_index
            ]

            x_min = int(max(0, round(x_min)))
            y_min = int(max(0, round(y_min)))
            x_max = int(min(frame_width - 1, round(x_max)))
            y_max = int(min(frame_height - 1, round(y_max)))

            center_x = (x_min + x_max) / 2.0
            center_y = (y_min + y_max) / 2.0

            bbox_width = max(0, x_max - x_min)
            bbox_height = max(0, y_max - y_min)
            bbox_area = bbox_width * bbox_height

            frame_area = frame_width * frame_height

            horizontal_error = (
                center_x - (frame_width / 2.0)
            ) / (frame_width / 2.0)

            area_ratio = (
                bbox_area / frame_area
                if frame_area > 0
                else 0.0
            )

            message.detected = True
            message.confidence = float(
                confidences[target_index]
            )

            message.x_min = x_min
            message.y_min = y_min
            message.x_max = x_max
            message.y_max = y_max

            message.center_x = float(center_x)
            message.center_y = float(center_y)

            message.horizontal_error = float(
                horizontal_error
            )
            message.area_ratio = float(area_ratio)
            self._note("target", [x_min, y_min, x_max, y_max])
        else:
            self.follow.pop("target", None)

        self.publisher.publish(message)

        now = time.perf_counter()

        if now - self.last_log_time >= self.log_interval_sec:
            self.get_logger().info(
                f"camera={self.camera.get_capture_fps():.2f} FPS | "
                f"detect={detector_fps:.2f} FPS | "
                f"persons={message.person_count} | "
                f"source={self.detector_source} | "
                f"infer={inference_ms:.1f} ms | "
                f"age={frame_age_ms:.1f} ms | "
                f"e2e={end_to_end_ms:.1f} ms"
            )

            self.last_log_time = now

    def destroy_node(self):
        if hasattr(self, "detection_stop_event"):
            self.detection_stop_event.set()

        if (
            hasattr(self, "detection_thread")
            and self.detection_thread is not None
        ):
            self.detection_thread.join(timeout=3.0)

        if getattr(self, "remote", None) is not None:
            self.remote.stop()

        if hasattr(self, "camera") and self.camera is not None:
            self.camera.stop()

        return super().destroy_node()


def main(args=None) -> None:
    # No motion command is published here, so no stop_fn; run_node still gives a clean
    # SIGINT/SIGTERM shutdown (camera thread joined, context closed after destroy_node).
    run_node(PersonDetectorNode, args=args)


if __name__ == "__main__":
    main()
