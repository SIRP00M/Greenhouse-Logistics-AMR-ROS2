#!/usr/bin/env python3
# flake8: noqa: Q000  (this project uses double-quoted strings)
"""
ROS 2 <-> Raspberry Pi Pico serial bridge (host-side safety layer).

Host-side responsibilities (independent of the Pico firmware's own timeouts):
  * Only drive when the Pico reports MODE AUTO and the link is healthy.
  * Link health comes from *valid* telemetry (ENC / MODE / RC / PONG ...). When the Pico is silent the
    bridge probes with PING, then declares a LINK FAULT: motion is cancelled (STOP) and driving is
    disabled until telemetry returns.
  * Serial read/write errors close the port and trigger bounded exponential-backoff reconnection.
  * After a fault, reconnect or mode change to AUTO NO old command is replayed: driving resumes only
    after the Pico reports AUTO, a hold-off has elapsed, and a NEW /cmd_vel arrived after that point.
  * STOP is written on shutdown (SIGINT/SIGTERM) while the port is still open.

Firmware-side safety (AUTO/RC timeouts, FAILSAFE, stop_all) is separate and is NOT validated here.
"""

import math
import time

import serial

import rclpy
from rclpy.node import Node

from diagnostic_msgs.msg import DiagnosticStatus, KeyValue
from geometry_msgs.msg import Twist
from std_msgs.msg import Int16MultiArray, Int64MultiArray, String
from .safe_run import run_node

# Link states
DISCONNECTED = "DISCONNECTED"
CONNECTING = "CONNECTING"
ONLINE = "ONLINE"
FAULT = "FAULT"

VALID_STATUS_WORDS = ("PICO_READY", "PICO_AUTO_MANUAL_READY", "PONG", "ENC_RESET_OK")


class PicoMotorBridge(Node):

    def __init__(self):
        super().__init__("pico_motor_bridge")

        # ====================================================
        # PARAMETERS
        # ====================================================

        self.declare_parameter("port", "/dev/ttyACM0")
        self.declare_parameter("baud", 115200)

        self.declare_parameter("max_command", 1000)

        self.declare_parameter("max_linear_x", 0.50)
        self.declare_parameter("max_linear_y", 0.50)
        self.declare_parameter("max_angular_z", 1.50)

        # Robot geometry, measured: must match firmware/pico/robot_values.py
        self.declare_parameter("wheel_radius", 0.0498)
        self.declare_parameter("track_width", 0.2855)
        self.declare_parameter("wheel_base", 0.465)
        self.declare_parameter("strafe_scale_left", 0.893)
        self.declare_parameter("strafe_scale_right", 0.922)
        self.declare_parameter("max_wheel_rad_s", 4.5)     # the Pico's speed at MOTOR 1000

        self.declare_parameter("cmd_timeout", 0.50)
        self.declare_parameter("send_rate", 20.0)

        # Link supervision
        self.declare_parameter("ping_after_silence", 0.30)
        self.declare_parameter("ping_period", 0.25)
        self.declare_parameter("telemetry_timeout", 1.00)
        self.declare_parameter("reopen_after_fault", 3.00)
        self.declare_parameter("reconnect_initial", 0.50)
        self.declare_parameter("reconnect_max", 5.00)
        self.declare_parameter("settle_time", 1.00)
        self.declare_parameter("resume_holdoff", 0.50)

        self.port = str(self.get_parameter("port").value)
        self.baud = int(self.get_parameter("baud").value)
        self.max_command = int(self.get_parameter("max_command").value)
        self.max_linear_x = float(self.get_parameter("max_linear_x").value)
        self.max_linear_y = float(self.get_parameter("max_linear_y").value)
        self.max_angular_z = float(self.get_parameter("max_angular_z").value)
        for name in ("wheel_radius", "track_width", "wheel_base", "strafe_scale_left",
                     "strafe_scale_right", "max_wheel_rad_s"):
            setattr(self, name, float(self.get_parameter(name).value))
        self.cmd_timeout = float(self.get_parameter("cmd_timeout").value)
        self.send_rate = float(self.get_parameter("send_rate").value)

        self.ping_after_silence = float(self.get_parameter("ping_after_silence").value)
        self.ping_period = float(self.get_parameter("ping_period").value)
        self.telemetry_timeout = float(self.get_parameter("telemetry_timeout").value)
        self.reopen_after_fault = float(self.get_parameter("reopen_after_fault").value)
        self.reconnect_initial = float(self.get_parameter("reconnect_initial").value)
        self.reconnect_max = float(self.get_parameter("reconnect_max").value)
        self.settle_time = float(self.get_parameter("settle_time").value)
        self.resume_holdoff = float(self.get_parameter("resume_holdoff").value)

        # ====================================================
        # STATE
        # ====================================================

        self.latest_cmd = Twist()
        self.last_cmd_time = 0.0
        self.rx_buffer = ""

        # ROS cannot drive until the Pico explicitly reports AUTO
        self.control_mode = "UNKNOWN"

        self.ser = None
        self.link_state = DISCONNECTED

        now = time.monotonic()
        self.last_rx_time = 0.0            # last VALID telemetry line
        self.last_ping_time = 0.0
        self.fault_since = 0.0
        self.settle_until = 0.0
        self.next_connect_time = now
        self.reconnect_delay = self.reconnect_initial
        # A command is usable only if it arrived at/after this time (no replay after fault/reconnect)
        self.resume_after = now

        # Counters for diagnostics / research logging
        self.rx_valid_lines = 0
        self.rx_bad_lines = 0
        self.tx_errors = 0
        self.rx_errors = 0
        self.reconnect_count = 0
        self.fault_count = 0
        self.pings_sent = 0
        self.last_error = ""
        self.last_status_time = 0.0

        # ====================================================
        # ROS
        # ====================================================

        # depth 1: only the newest velocity command is meaningful
        self.create_subscription(Twist, "/cmd_vel", self.cmd_callback, 1)

        self.encoder_pub = self.create_publisher(Int64MultiArray, "/wheel_encoder_ticks", 20)
        self.mode_pub = self.create_publisher(String, "/control_mode", 10)
        self.rc_pub = self.create_publisher(Int16MultiArray, "/rc_channels", 10)
        self.status_pub = self.create_publisher(DiagnosticStatus, "/pico_status", 1)

        self.create_timer(1.0 / self.send_rate, self.send_motor_command)
        self.create_timer(0.01, self.read_serial)
        self.create_timer(0.10, self.link_monitor)

        self.get_logger().info("============================================")
        self.get_logger().info(" PICO MANUAL / AUTO BRIDGE READY")
        self.get_logger().info(f" Port          : {self.port}")
        self.get_logger().info(f" Baud          : {self.baud}")
        self.get_logger().info(" /cmd_vel      : AUTO input")
        self.get_logger().info(" /control_mode : AUTO / IDLE / MANUAL / LINK_FAULT")
        self.get_logger().info(" /pico_status  : link diagnostics (1 Hz)")
        self.get_logger().info(" /wheel_encoder_ticks")
        self.get_logger().info("============================================")

    # ========================================================
    # UTIL
    # ========================================================

    @staticmethod
    def clamp(value, minimum, maximum):
        return max(minimum, min(maximum, value))

    # ========================================================
    # CMD_VEL
    # ========================================================

    def cmd_callback(self, msg):
        if not all(map(math.isfinite, (msg.linear.x, msg.linear.y, msg.angular.z))):
            # clamp() would turn NaN into full speed
            self.get_logger().error(
                "Non-finite /cmd_vel; stopping", throttle_duration_sec=2.0
            )
            msg = Twist()

        self.latest_cmd = msg
        self.last_cmd_time = time.monotonic()

    def command_is_fresh(self, now):
        """Return True only for a recent command that also arrived after the last fault/reconnect."""
        return (
            self.last_cmd_time != 0.0
            and self.last_cmd_time >= self.resume_after
            and now - self.last_cmd_time <= self.cmd_timeout
        )

    def calculate_motor_commands(self):
        """/cmd_vel (m/s, rad/s) -> wheel speeds as a fraction of the Pico's maximum, FL FR RL RR."""
        vx = self.clamp(self.latest_cmd.linear.x, -self.max_linear_x, self.max_linear_x)
        vy = self.clamp(self.latest_cmd.linear.y, -self.max_linear_y, self.max_linear_y)
        wz = self.clamp(self.latest_cmd.angular.z, -self.max_angular_z, self.max_angular_z)

        # rollers slip sideways, so the wheels must turn further than the robot moves
        vy /= self.strafe_scale_left if vy > 0 else self.strafe_scale_right
        turn = wz * (self.track_width + self.wheel_base) / 2.0

        wheels = [(vx - vy - turn), (vx + vy + turn), (vx + vy - turn), (vx - vy + turn)]
        wheels = [w / self.wheel_radius / self.max_wheel_rad_s for w in wheels]

        # too fast for one wheel: slow all four together so the direction is kept
        peak = max(1.0, *(abs(w) for w in wheels))

        return [int(round(w / peak * self.max_command)) for w in wheels]

    # ========================================================
    # SERIAL LINK (open / close / reconnect)
    # ========================================================

    def try_connect(self, now):
        try:
            self.ser = serial.Serial(
                port=self.port,
                baudrate=self.baud,
                timeout=0.0,
                write_timeout=0.05,
            )
        except (serial.SerialException, OSError, ValueError) as exc:
            self.ser = None
            self.last_error = f"open failed: {exc}"
            self.link_state = DISCONNECTED
            self.next_connect_time = now + self.reconnect_delay
            self.get_logger().warning(
                f"Cannot open {self.port} ({exc}); retry in {self.reconnect_delay:.1f}s",
                throttle_duration_sec=5.0,
            )
            self.reconnect_delay = min(self.reconnect_delay * 2.0, self.reconnect_max)
            return

        # The Pico may reset when the port opens: stay quiet while it settles
        self.link_state = CONNECTING
        self.settle_until = now + self.settle_time
        self.rx_buffer = ""
        self.last_rx_time = now
        self.control_mode = "UNKNOWN"
        self.reconnect_delay = self.reconnect_initial
        self.get_logger().info(f"Opened Pico: {self.port} @ {self.baud}")

    def close_port(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None

    def handle_link_loss(self, reason):
        """Port error: close, forget the mode, never replay old commands, reconnect with back-off."""
        now = time.monotonic()
        self.last_error = reason
        self.close_port()
        self.link_state = DISCONNECTED
        self.control_mode = "UNKNOWN"
        self.latest_cmd = Twist()
        self.resume_after = now + self.resume_holdoff
        self.next_connect_time = now + self.reconnect_delay
        self.reconnect_delay = min(self.reconnect_delay * 2.0, self.reconnect_max)
        self.reconnect_count += 1
        self.publish_mode("LINK_FAULT")
        self.get_logger().error(f"Serial link lost: {reason}")

    def write_line(self, line):
        if self.ser is None or self.link_state in (DISCONNECTED, CONNECTING):
            return False

        try:
            self.ser.write((line.strip() + "\n").encode("utf-8"))
            return True

        except serial.SerialTimeoutException as exc:
            self.tx_errors += 1
            self.last_error = f"write timeout: {exc}"
            return False

        except (serial.SerialException, OSError) as exc:
            self.tx_errors += 1
            self.handle_link_loss(f"write failed: {exc}")
            return False

    # ========================================================
    # LINK SUPERVISION (heartbeat)
    # ========================================================

    def link_monitor(self):
        now = time.monotonic()

        self.publish_status(now)

        if self.ser is None:
            if now >= self.next_connect_time:
                self.try_connect(now)
            return

        if self.link_state == CONNECTING:
            if now >= self.settle_until:
                try:
                    self.ser.reset_input_buffer()
                    self.ser.reset_output_buffer()
                except (serial.SerialException, OSError) as exc:
                    self.handle_link_loss(f"reset failed: {exc}")
                    return
                self.link_state = ONLINE
                self.last_rx_time = now
                self.resume_after = now + self.resume_holdoff
                self.get_logger().info("Serial link settled; waiting for Pico telemetry")
            return

        silence = now - self.last_rx_time

        if (
            silence > self.ping_after_silence
            and now - self.last_ping_time >= self.ping_period
        ):
            self.last_ping_time = now
            self.pings_sent += 1
            self.write_line("PING")

        if self.link_state == ONLINE and silence > self.telemetry_timeout:
            self.enter_fault(now, silence)

        elif (
            self.link_state == FAULT
            and now - self.fault_since > self.reopen_after_fault
        ):
            # Still silent: the file descriptor may be stale (USB re-enumeration). Re-open.
            self.handle_link_loss("Pico silent; re-opening port")

    def enter_fault(self, now, silence):
        self.link_state = FAULT
        self.fault_since = now
        self.fault_count += 1
        self.control_mode = "UNKNOWN"          # cancels driving
        self.latest_cmd = Twist()              # drop any stored motion command
        self.resume_after = now + self.resume_holdoff
        self.last_error = f"no valid telemetry for {silence:.2f}s"
        self.get_logger().error(f"PICO LINK FAULT: {self.last_error}; motion cancelled")
        self.write_line("STOP")
        self.publish_mode("LINK_FAULT")

    def clear_fault(self, now):
        self.link_state = ONLINE
        # Old commands stay invalid: a NEW /cmd_vel is needed after the hold-off
        self.latest_cmd = Twist()
        self.resume_after = now + self.resume_holdoff
        self.control_mode = "UNKNOWN"          # wait for an explicit MODE from the Pico
        self.get_logger().info("Pico telemetry restored; waiting for MODE and a fresh command")

    # ========================================================
    # SEND
    # ========================================================

    def send_motor_command(self):
        if self.link_state != ONLINE or self.control_mode != "AUTO":
            return

        now = time.monotonic()

        if not self.command_is_fresh(now):
            self.write_line("STOP")
            return

        fl, fr, rl, rr = self.calculate_motor_commands()
        self.write_line(f"MOTOR {fl} {fr} {rl} {rr}")

    # ========================================================
    # RECEIVE
    # ========================================================

    def read_serial(self):
        if self.ser is None:
            return

        try:
            waiting = self.ser.in_waiting

            if waiting <= 0:
                return

            data = self.ser.read(waiting)

        except (serial.SerialException, OSError) as exc:
            self.rx_errors += 1
            self.handle_link_loss(f"read failed: {exc}")
            return

        # Boot noise while the Pico resets is discarded
        if not data or self.link_state == CONNECTING:
            return

        self.rx_buffer += data.decode("utf-8", errors="ignore")

        if len(self.rx_buffer) > 8192:
            self.rx_buffer = self.rx_buffer[-4096:]

        while "\n" in self.rx_buffer:
            line, self.rx_buffer = self.rx_buffer.split("\n", 1)
            line = line.strip()

            if line:
                self.handle_serial_line(line)

    def note_valid_telemetry(self):
        now = time.monotonic()
        self.last_rx_time = now
        self.rx_valid_lines += 1

        if self.link_state == FAULT:
            self.clear_fault(now)

    def publish_mode(self, mode):
        msg = String()
        msg.data = mode
        self.mode_pub.publish(msg)

    def handle_serial_line(self, line):
        parts = line.split()

        if not parts:
            return

        if parts[0] == "ENC" and len(parts) == 5:
            try:
                values = [int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4])]
            except ValueError:
                self.rx_bad_lines += 1
                return

            self.note_valid_telemetry()
            msg = Int64MultiArray()
            msg.data = values
            self.encoder_pub.publish(msg)
            return

        if parts[0] == "MODE" and len(parts) >= 2:
            self.note_valid_telemetry()
            new_mode = parts[1].upper()

            if new_mode != self.control_mode:
                self.control_mode = new_mode
                self.get_logger().info(f"CONTROL MODE -> {self.control_mode}")

                if new_mode == "AUTO":
                    # Entering AUTO never inherits an older command
                    self.resume_after = max(
                        self.resume_after,
                        time.monotonic() + self.resume_holdoff,
                    )

            self.publish_mode(self.control_mode)
            return

        if parts[0] == "RC" and len(parts) >= 2:
            try:
                channels = [int(value) for value in parts[1:]]
            except ValueError:
                self.rx_bad_lines += 1
                return

            self.note_valid_telemetry()
            msg = Int16MultiArray()
            msg.data = channels
            self.rc_pub.publish(msg)
            return

        if parts[0] == "FAULT":
            # "FAULT STALL ...": the Pico stopped a wheel that did not turn and waits for a zero command
            self.note_valid_telemetry()
            self.last_error = line
            self.get_logger().error(f"Pico: {line}")
            return

        if line in VALID_STATUS_WORDS:
            self.note_valid_telemetry()
            self.get_logger().info(f"Pico: {line}")
            return

        self.rx_bad_lines += 1

    # ========================================================
    # DIAGNOSTICS
    # ========================================================

    def publish_status(self, now):
        if now - self.last_status_time < 1.0:
            return
        self.last_status_time = now

        status = DiagnosticStatus()
        status.name = "pico_motor_bridge"
        status.hardware_id = self.port

        if self.link_state == ONLINE:
            status.level = DiagnosticStatus.OK
            status.message = "link ok"
        elif self.link_state == CONNECTING:
            status.level = DiagnosticStatus.WARN
            status.message = "connecting"
        else:
            status.level = DiagnosticStatus.ERROR
            status.message = self.link_state.lower()

        values = {
            "link_state": self.link_state,
            "control_mode": self.control_mode,
            "silence_ms": f"{(now - self.last_rx_time) * 1000.0:.0f}",
            "rx_valid_lines": self.rx_valid_lines,
            "rx_bad_lines": self.rx_bad_lines,
            "tx_errors": self.tx_errors,
            "rx_errors": self.rx_errors,
            "pings_sent": self.pings_sent,
            "fault_count": self.fault_count,
            "reconnect_count": self.reconnect_count,
            "last_error": self.last_error,
        }
        for key, value in values.items():
            status.values.append(KeyValue(key=key, value=str(value)))

        self.status_pub.publish(status)

    # ========================================================
    # SHUTDOWN
    # ========================================================

    def destroy_node(self):
        try:
            if self.ser is not None and self.ser.is_open:
                self.ser.write(b"STOP\n")
                self.ser.flush()
                time.sleep(0.05)
        except Exception:
            pass

        self.close_port()
        return super().destroy_node()


def main(args=None):
    run_node(PicoMotorBridge, args=args)


if __name__ == "__main__":
    main()
