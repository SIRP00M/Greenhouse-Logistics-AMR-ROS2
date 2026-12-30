#!/usr/bin/env python3
"""Research logger: records perception, control, link and system health to CSV without ever
blocking a control loop.

Result classes (parameter `result_class`): sim | bench | greenhouse. Simulated data can never be filed
as greenhouse data: `greenhouse` requires `hardware_confirmed:=true` (an explicit operator statement).
Each run directory gets manifest.json (configuration, timestamps, software versions, provenance).
"""

import datetime
import json
import os
import pathlib
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data

from diagnostic_msgs.msg import DiagnosticStatus
from geometry_msgs.msg import Twist
from std_msgs.msg import Int64MultiArray, String

from greenhouse_vision_msgs.msg import PersonDetection

from . import provenance, system_metrics
from .bounded_writer import BoundedCsvWriter
from .safe_run import run_node

RESULT_CLASSES = ("sim", "bench", "greenhouse")
PROVENANCE = {
    "sim": "SIMULATED",
    "bench": "PHYSICAL_BENCH",
    "greenhouse": "PHYSICAL_FIELD",
}


def log_root(configured):
    """Log directory; empty (the launch default) means ~/amr_logs, never the current directory."""
    return pathlib.Path(configured or "~/amr_logs").expanduser()


class ResearchLogger(Node):

    def __init__(self):
        super().__init__("research_logger")

        self.declare_parameter("output_dir", "")
        self.declare_parameter("run_label", "run")
        self.declare_parameter("result_class", "bench")
        self.declare_parameter("hardware_confirmed", False)
        self.declare_parameter("profile", "")   # runtime profile name, recorded for provenance
        self.declare_parameter("queue_rows", 2000)
        self.declare_parameter("system_period_s", 1.0)
        self.declare_parameter("vcgencmd_period_s", 5.0)

        result_class = str(self.get_parameter("result_class").value)
        hardware = bool(self.get_parameter("hardware_confirmed").value)

        if result_class not in RESULT_CLASSES:
            raise ValueError(f"result_class must be one of {RESULT_CLASSES}")
        if result_class == "greenhouse" and not hardware:
            raise ValueError("greenhouse results require hardware_confirmed:=true")
        if result_class == "sim" and hardware:
            raise ValueError("sim results cannot claim physical hardware")

        label = str(self.get_parameter("run_label").value)
        started = datetime.datetime.now(datetime.timezone.utc)
        self.run_id = started.strftime("%Y%m%dT%H%M%SZ") + "_" + label
        self.run_dir = log_root(
            str(self.get_parameter("output_dir").value)
        ) / result_class / self.run_id

        self.writer = BoundedCsvWriter(
            str(self.run_dir),
            max_rows=int(self.get_parameter("queue_rows").value),
        )
        self._declare_streams()

        source = provenance.source_state()
        self.manifest = {
            "run_id": self.run_id,
            "result_class": result_class,
            "data_provenance": PROVENANCE[result_class],
            "physical_hardware": hardware,
            "started_utc": started.isoformat(),
            **source,
            **provenance.host_info(),
            "data_quality_flags": provenance.quality_flags(source),
            "profile": str(self.get_parameter("profile").value),
            "ros_distro": os.environ.get("ROS_DISTRO"),
            "parameters": {
                "queue_rows": int(self.get_parameter("queue_rows").value),
                "system_period_s": float(self.get_parameter("system_period_s").value),
            },
        }
        self._write_manifest()

        # Sensor-style QoS for high-rate streams: a slow logger must not push back on publishers.
        self.create_subscription(PersonDetection, "/person_detection", self.on_detection, qos_profile_sensor_data)
        self.create_subscription(Twist, "/cmd_vel", self.on_cmd, qos_profile_sensor_data)
        self.create_subscription(Int64MultiArray, "/wheel_encoder_ticks", self.on_encoder, qos_profile_sensor_data)
        self.create_subscription(String, "/control_mode", self.on_mode, 10)
        self.create_subscription(String, "/follow_state", self.on_follow_state, 10)
        for topic in ("/pico_status", "/camera_status", "/follower_status"):
            self.create_subscription(
                DiagnosticStatus, topic,
                lambda msg, t=topic: self.on_status(t, msg), 10,
            )

        self._cpu_prev = system_metrics.read_cpu_times()
        self._swap_prev = system_metrics.read_swap_counters()
        self._throttled = None
        self._last_vcgencmd = 0.0
        self._last_drop_reported = 0

        self.create_timer(
            float(self.get_parameter("system_period_s").value),
            self.on_system_tick,
        )

        self.get_logger().info(
            f"Research logger: class={result_class} provenance={PROVENANCE[result_class]} dir={self.run_dir}"
        )

    # ------------------------------------------------------------------
    def _declare_streams(self):
        w = self.writer
        w.declare("detection", ["t_ros", "t_wall", "detected", "persons", "confidence", "detector_fps",
                                "inference_ms", "frame_age_ms", "end_to_end_ms", "horizontal_error", "area_ratio"])
        w.declare("cmd_vel", ["t_wall", "linear_x", "linear_y", "angular_z"])
        w.declare("encoder", ["t_wall", "fl", "fr", "rl", "rr"])
        w.declare("mode", ["t_wall", "control_mode"])
        w.declare("follow_state", ["t_wall", "state"])
        w.declare("status", ["t_wall", "topic", "level", "message", "values_json"])
        w.declare("system", ["t_wall", "cpu_pct", "mem_used_mb", "swap_used_mb", "swap_in_pages_s",
                             "swap_out_pages_s", "cpu_temp_c", "cpu_freq_mhz", "throttled_hex",
                             "log_queue_depth", "log_rows_dropped_total"])
        w.declare("events", ["t_wall", "kind", "detail"])

    def _write_manifest(self):
        (self.run_dir / "manifest.json").write_text(json.dumps(self.manifest, indent=2))

    # ------------------------------------------------------------------
    # Callbacks: build a row, enqueue, return. No I/O, no locks, no sleeps.
    def on_detection(self, m):
        self.writer.submit("detection", [
            f"{m.stamp.sec}.{m.stamp.nanosec:09d}", f"{time.time():.6f}", int(m.detected), m.person_count,
            f"{m.confidence:.3f}", f"{m.detector_fps:.2f}", f"{m.inference_ms:.2f}", f"{m.frame_age_ms:.2f}",
            f"{m.end_to_end_ms:.2f}", f"{m.horizontal_error:.4f}", f"{m.area_ratio:.5f}"])

    def on_cmd(self, m):
        self.writer.submit("cmd_vel", [f"{time.time():.6f}", m.linear.x, m.linear.y, m.angular.z])

    def on_encoder(self, m):
        self.writer.submit("encoder", [f"{time.time():.6f}", *list(m.data)[:4]])

    def on_mode(self, m):
        self.writer.submit("mode", [f"{time.time():.6f}", m.data])

    def on_follow_state(self, m):
        self.writer.submit("follow_state", [f"{time.time():.6f}", m.data])

    def on_status(self, topic, m):
        self.writer.submit("status", [
            f"{time.time():.6f}", topic, int.from_bytes(m.level, "little") if isinstance(m.level, bytes) else m.level,
            m.message, json.dumps({kv.key: kv.value for kv in m.values})])

    def on_system_tick(self):
        now = time.monotonic()
        period = float(self.get_parameter("system_period_s").value)

        cpu_now = system_metrics.read_cpu_times()
        cpu_pct = system_metrics.cpu_percent(self._cpu_prev, cpu_now)
        self._cpu_prev = cpu_now

        mem = system_metrics.read_meminfo() or {}
        swap_now = system_metrics.read_swap_counters()
        swap_in = swap_out = None
        if swap_now and self._swap_prev:
            swap_in = (swap_now[0] - self._swap_prev[0]) / period
            swap_out = (swap_now[1] - self._swap_prev[1]) / period
        self._swap_prev = swap_now

        # vcgencmd spawns a process: rate-limited (Raspberry Pi only; "NA" elsewhere)
        if now - self._last_vcgencmd >= float(self.get_parameter("vcgencmd_period_s").value):
            self._last_vcgencmd = now
            self._throttled = system_metrics.read_throttled()

        def fmt(value, spec="{:.2f}"):
            return "NA" if value is None else spec.format(value)

        self.writer.submit("system", [
            f"{time.time():.6f}", fmt(cpu_pct, "{:.1f}"), fmt(mem.get("mem_used_mb"), "{:.0f}"),
            fmt(mem.get("swap_used_mb"), "{:.0f}"), fmt(swap_in), fmt(swap_out),
            fmt(system_metrics.read_cpu_temp_c(), "{:.1f}"), fmt(system_metrics.read_cpu_freq_mhz(), "{:.0f}"),
            "NA" if self._throttled is None else f"0x{self._throttled:x}",
            self.writer.depth(), self.writer.dropped])

        self.manifest.update(rows_written=self.writer.written, rows_dropped=self.writer.dropped,
                             max_queue_depth=self.writer.max_depth_seen, last_update_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        self._write_manifest()    # small file, once per period: a killed run keeps a usable manifest

        if self.writer.dropped != self._last_drop_reported:
            self.writer.submit("events", [
                f"{time.time():.6f}", "log_rows_dropped",
                f"total={self.writer.dropped} (logger could not keep up)"])
            self.get_logger().warning(f"Logger dropped rows: total={self.writer.dropped}")
            self._last_drop_reported = self.writer.dropped

    # ------------------------------------------------------------------
    def destroy_node(self):
        self.manifest.update({
            "ended_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "rows_written": self.writer.written,
            "rows_dropped": self.writer.dropped,
            "max_queue_depth": self.writer.max_depth_seen,
        })
        self.writer.close()
        self._write_manifest()
        return super().destroy_node()


def main(args=None):
    run_node(ResearchLogger, args=args)


if __name__ == "__main__":
    main()
