#!/usr/bin/env python3

import time
import serial

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import Twist
from std_msgs.msg import Int16MultiArray, Int64MultiArray, String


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

        self.declare_parameter("cmd_timeout", 0.50)
        self.declare_parameter("send_rate", 20.0)

        self.port = str(
            self.get_parameter("port").value
        )

        self.baud = int(
            self.get_parameter("baud").value
        )

        self.max_command = int(
            self.get_parameter("max_command").value
        )

        self.max_linear_x = float(
            self.get_parameter("max_linear_x").value
        )

        self.max_linear_y = float(
            self.get_parameter("max_linear_y").value
        )

        self.max_angular_z = float(
            self.get_parameter("max_angular_z").value
        )

        self.cmd_timeout = float(
            self.get_parameter("cmd_timeout").value
        )

        self.send_rate = float(
            self.get_parameter("send_rate").value
        )

        # ====================================================
        # STATE
        # ====================================================

        self.latest_cmd = Twist()
        self.last_cmd_time = 0.0

        self.rx_buffer = ""

        # ROS cannot drive until Pico explicitly reports AUTO
        self.control_mode = "UNKNOWN"

        # ====================================================
        # SERIAL
        # ====================================================

        self.get_logger().info(
            f"Opening Pico: {self.port} @ {self.baud}"
        )

        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baud,
            timeout=0.0,
            write_timeout=0.05,
        )

        # Pico can reset when serial opens
        time.sleep(1.0)

        try:
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
        except Exception:
            pass

        # ====================================================
        # ROS
        # ====================================================

        self.create_subscription(
            Twist,
            "/cmd_vel",
            self.cmd_callback,
            10,
        )

        self.encoder_pub = self.create_publisher(
            Int64MultiArray,
            "/wheel_encoder_ticks",
            20,
        )

        self.mode_pub = self.create_publisher(
            String,
            "/control_mode",
            10,
        )

        self.rc_pub = self.create_publisher(
            Int16MultiArray,
            "/rc_channels",
            10,
        )

        self.create_timer(
            1.0 / self.send_rate,
            self.send_motor_command,
        )

        self.create_timer(
            0.01,
            self.read_serial,
        )

        self.get_logger().info(
            "============================================"
        )
        self.get_logger().info(
            " PICO MANUAL / AUTO BRIDGE READY"
        )
        self.get_logger().info(
            f" Port          : {self.port}"
        )
        self.get_logger().info(
            f" Baud          : {self.baud}"
        )
        self.get_logger().info(
            " /cmd_vel      : AUTO input"
        )
        self.get_logger().info(
            " /control_mode : AUTO / IDLE / MANUAL"
        )
        self.get_logger().info(
            " /rc_channels  : FlySky channels"
        )
        self.get_logger().info(
            " /wheel_encoder_ticks"
        )
        self.get_logger().info(
            "============================================"
        )

    # ========================================================
    # UTIL
    # ========================================================

    @staticmethod
    def clamp(value, minimum, maximum):
        return max(
            minimum,
            min(maximum, value),
        )

    # ========================================================
    # CMD_VEL
    # ========================================================

    def cmd_callback(self, msg):
        self.latest_cmd = msg
        self.last_cmd_time = time.monotonic()

    # ========================================================
    # MECANUM MIXER
    # ========================================================

    def calculate_motor_commands(self):

        x = (
            self.latest_cmd.linear.x
            / max(self.max_linear_x, 1e-6)
        )

        y = (
            self.latest_cmd.linear.y
            / max(self.max_linear_y, 1e-6)
        )

        z = (
            self.latest_cmd.angular.z
            / max(self.max_angular_z, 1e-6)
        )

        x = self.clamp(x, -1.0, 1.0)
        y = self.clamp(y, -1.0, 1.0)
        z = self.clamp(z, -1.0, 1.0)

        fl = x - y - z
        fr = x + y + z
        rl = x + y - z
        rr = x - y + z

        peak = max(
            abs(fl),
            abs(fr),
            abs(rl),
            abs(rr),
            1.0,
        )

        fl /= peak
        fr /= peak
        rl /= peak
        rr /= peak

        return [
            int(round(fl * self.max_command)),
            int(round(fr * self.max_command)),
            int(round(rl * self.max_command)),
            int(round(rr * self.max_command)),
        ]

    # ========================================================
    # SERIAL WRITE
    # ========================================================

    def write_line(self, line):

        try:
            self.ser.write(
                (line.strip() + "\n").encode("utf-8")
            )

        except (
            serial.SerialException,
            serial.SerialTimeoutException,
        ) as exc:

            self.get_logger().error(
                f"Serial write failed: {exc}"
            )

    # ========================================================
    # AUTO MOTOR OUTPUT
    # ========================================================

    def send_motor_command(self):

        # MANUAL / IDLE = Raspberry Pi has NO motor authority
        if self.control_mode != "AUTO":
            return

        now = time.monotonic()

        # AUTO failsafe
        if (
            self.last_cmd_time == 0.0
            or
            now - self.last_cmd_time > self.cmd_timeout
        ):
            self.write_line("STOP")
            return

        fl, fr, rl, rr = (
            self.calculate_motor_commands()
        )

        self.write_line(
            f"MOTOR {fl} {fr} {rl} {rr}"
        )

    # ========================================================
    # SERIAL READ
    # ========================================================

    def read_serial(self):

        try:
            waiting = self.ser.in_waiting

            if waiting <= 0:
                return

            data = self.ser.read(waiting)

        except serial.SerialException as exc:

            self.get_logger().error(
                f"Serial read failed: {exc}"
            )
            return

        if not data:
            return

        self.rx_buffer += data.decode(
            "utf-8",
            errors="ignore",
        )

        if len(self.rx_buffer) > 8192:
            self.rx_buffer = self.rx_buffer[-4096:]

        while "\n" in self.rx_buffer:

            line, self.rx_buffer = (
                self.rx_buffer.split("\n", 1)
            )

            line = line.strip()

            if line:
                self.handle_serial_line(line)

    # ========================================================
    # SERIAL PARSER
    # ========================================================

    def handle_serial_line(self, line):

        parts = line.split()

        if not parts:
            return

        # ----------------------------------------------------
        # ENC FL FR RL RR
        # ----------------------------------------------------

        if (
            parts[0] == "ENC"
            and len(parts) == 5
        ):

            try:
                values = [
                    int(parts[1]),
                    int(parts[2]),
                    int(parts[3]),
                    int(parts[4]),
                ]
            except ValueError:
                return

            msg = Int64MultiArray()
            msg.data = values

            self.encoder_pub.publish(msg)
            return

        # ----------------------------------------------------
        # MODE AUTO
        # MODE IDLE
        # MODE MANUAL
        # MODE FAILSAFE
        # ----------------------------------------------------

        if (
            parts[0] == "MODE"
            and len(parts) >= 2
        ):

            new_mode = parts[1].upper()

            if new_mode != self.control_mode:

                self.control_mode = new_mode

                self.get_logger().info(
                    f"CONTROL MODE -> {self.control_mode}"
                )

            msg = String()
            msg.data = self.control_mode

            self.mode_pub.publish(msg)
            return

        # ----------------------------------------------------
        # RC CH1 CH2 ... CH14
        # ----------------------------------------------------

        if (
            parts[0] == "RC"
            and len(parts) >= 2
        ):

            try:
                channels = [
                    int(value)
                    for value in parts[1:]
                ]
            except ValueError:
                return

            msg = Int16MultiArray()
            msg.data = channels

            self.rc_pub.publish(msg)
            return

        # ----------------------------------------------------
        # DEBUG
        # ----------------------------------------------------

        if line in (
            "PICO_READY",
            "PONG",
            "ENC_RESET_OK",
        ):

            self.get_logger().info(
                f"Pico: {line}"
            )

    # ========================================================
    # SHUTDOWN
    # ========================================================

    def destroy_node(self):

        try:
            self.write_line("STOP")
            time.sleep(0.05)
        except Exception:
            pass

        try:
            if self.ser.is_open:
                self.ser.close()
        except Exception:
            pass

        return super().destroy_node()


def main(args=None):

    rclpy.init(args=args)

    node = PicoMotorBridge()

    try:
        rclpy.spin(node)

    except KeyboardInterrupt:
        pass

    finally:

        node.destroy_node()

        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
