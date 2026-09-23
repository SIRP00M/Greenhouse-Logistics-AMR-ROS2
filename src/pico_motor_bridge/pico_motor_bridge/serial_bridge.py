#!/usr/bin/env python3

import time

import serial

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import Twist
from std_msgs.msg import Int64MultiArray


class PicoMotorBridge(Node):

    def __init__(self):
        super().__init__("pico_motor_bridge")

        # ====================================================
        # PARAMETERS
        # ====================================================

        self.declare_parameter(
            "port",
            "/dev/ttyACM0",
        )

        self.declare_parameter(
            "baud",
            115200,
        )

        self.declare_parameter(
            "max_command",
            1000,
        )

        self.declare_parameter(
            "max_linear_x",
            0.50,
        )

        self.declare_parameter(
            "max_linear_y",
            0.50,
        )

        self.declare_parameter(
            "max_angular_z",
            1.50,
        )

        self.declare_parameter(
            "cmd_timeout",
            0.50,
        )

        self.declare_parameter(
            "send_rate",
            20.0,
        )

        # ====================================================
        # READ PARAMETERS
        # ====================================================

        self.port = str(
            self.get_parameter(
                "port"
            ).value
        )

        self.baud = int(
            self.get_parameter(
                "baud"
            ).value
        )

        self.max_command = int(
            self.get_parameter(
                "max_command"
            ).value
        )

        self.max_linear_x = float(
            self.get_parameter(
                "max_linear_x"
            ).value
        )

        self.max_linear_y = float(
            self.get_parameter(
                "max_linear_y"
            ).value
        )

        self.max_angular_z = float(
            self.get_parameter(
                "max_angular_z"
            ).value
        )

        self.cmd_timeout = float(
            self.get_parameter(
                "cmd_timeout"
            ).value
        )

        self.send_rate = float(
            self.get_parameter(
                "send_rate"
            ).value
        )

        # ====================================================
        # STATE
        # ====================================================

        self.latest_cmd = Twist()

        self.last_cmd_time = 0.0

        self.rx_buffer = ""

        self.encoder_packets = 0

        # ====================================================
        # SERIAL
        # ====================================================

        self.get_logger().info(
            f"Opening Pico: {self.port} @ {self.baud}"
        )

        try:
            self.ser = serial.Serial(
                port=self.port,
                baudrate=self.baud,
                timeout=0.0,
                write_timeout=0.05,
            )

        except serial.SerialException as exc:

            self.get_logger().error(
                f"Cannot open Pico serial: {exc}"
            )

            raise

        # Pico may reset when USB serial opens
        time.sleep(1.0)

        try:
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
        except Exception:
            pass

        # ====================================================
        # ROS
        # ====================================================

        self.cmd_sub = self.create_subscription(
            Twist,
            "/cmd_vel",
            self.cmd_callback,
            10,
        )

        self.encoder_pub = self.create_publisher(
            Int64MultiArray,
            "/wheel_encoder_ticks",
            10,
        )

        # Motor transmit loop
        self.send_timer = self.create_timer(
            1.0 / self.send_rate,
            self.send_motor_command,
        )

        # Fast serial RX reader
        self.read_timer = self.create_timer(
            0.01,
            self.read_serial,
        )

        self.get_logger().info(
            "========================================"
        )

        self.get_logger().info(
            " PICO MOTOR + ENCODER BRIDGE READY"
        )

        self.get_logger().info(
            f" Port       : {self.port}"
        )

        self.get_logger().info(
            f" Baud       : {self.baud}"
        )

        self.get_logger().info(
            " RX topic   : /cmd_vel"
        )

        self.get_logger().info(
            " Encoder    : /wheel_encoder_ticks"
        )

        self.get_logger().info(
            "========================================"
        )

    # ========================================================
    # UTIL
    # ========================================================

    @staticmethod
    def clamp(
        value,
        minimum,
        maximum,
    ):

        return max(
            minimum,
            min(maximum, value),
        )

    # ========================================================
    # CMD_VEL
    # ========================================================

    def cmd_callback(self, msg):

        self.latest_cmd = msg

        self.last_cmd_time = (
            time.monotonic()
        )

    # ========================================================
    # MECANUM MIXER
    # ========================================================

    def calculate_motor_commands(self):

        # Normalize cmd_vel into roughly -1 .. +1

        x = (
            self.latest_cmd.linear.x
            / max(
                self.max_linear_x,
                1e-6,
            )
        )

        y = (
            self.latest_cmd.linear.y
            / max(
                self.max_linear_y,
                1e-6,
            )
        )

        z = (
            self.latest_cmd.angular.z
            / max(
                self.max_angular_z,
                1e-6,
            )
        )

        x = self.clamp(x, -1.0, 1.0)
        y = self.clamp(y, -1.0, 1.0)
        z = self.clamp(z, -1.0, 1.0)

        # ====================================================
        # MECANUM MIX
        #
        # FL = x - y - z
        # FR = x + y + z
        # RL = x + y - z
        # RR = x - y + z
        #
        # This preserves the motor mixing we already used.
        # ====================================================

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

        commands = [
            int(
                round(
                    fl * self.max_command
                )
            ),
            int(
                round(
                    fr * self.max_command
                )
            ),
            int(
                round(
                    rl * self.max_command
                )
            ),
            int(
                round(
                    rr * self.max_command
                )
            ),
        ]

        return commands

    # ========================================================
    # SERIAL WRITE
    # ========================================================

    def write_line(self, line):

        try:

            data = (
                line.strip()
                + "\n"
            ).encode("utf-8")

            self.ser.write(data)

        except (
            serial.SerialException,
            serial.SerialTimeoutException,
        ) as exc:

            self.get_logger().error(
                f"Serial write failed: {exc}"
            )

    # ========================================================
    # SEND MOTOR COMMAND
    # ========================================================

    def send_motor_command(self):

        now = time.monotonic()

        # No cmd_vel yet OR command stale
        if (
            self.last_cmd_time == 0.0
            or
            now - self.last_cmd_time
            > self.cmd_timeout
        ):

            self.write_line(
                "STOP"
            )

            return

        fl, fr, rl, rr = (
            self.calculate_motor_commands()
        )

        command = (
            f"MOTOR "
            f"{fl} "
            f"{fr} "
            f"{rl} "
            f"{rr}"
        )

        self.write_line(
            command
        )

    # ========================================================
    # SERIAL RX
    # ========================================================

    def read_serial(self):

        try:

            waiting = (
                self.ser.in_waiting
            )

            if waiting <= 0:
                return

            data = self.ser.read(
                waiting
            )

        except serial.SerialException as exc:

            self.get_logger().error(
                f"Serial read failed: {exc}"
            )

            return

        if not data:
            return

        text = data.decode(
            "utf-8",
            errors="ignore",
        )

        self.rx_buffer += text

        # Prevent corrupted/incomplete serial stream
        # from growing forever.
        if len(self.rx_buffer) > 8192:

            self.rx_buffer = (
                self.rx_buffer[-4096:]
            )

        while "\n" in self.rx_buffer:

            line, self.rx_buffer = (
                self.rx_buffer.split(
                    "\n",
                    1,
                )
            )

            line = line.strip()

            if not line:
                continue

            self.handle_serial_line(
                line
            )

    # ========================================================
    # PARSE PICO MESSAGE
    # ========================================================

    def handle_serial_line(self, line):

        # Expected:
        #
        # ENC 123 456 789 1011

        if line.startswith("ENC "):

            parts = line.split()

            if len(parts) != 5:
                return

            try:

                ticks = [
                    int(parts[1]),
                    int(parts[2]),
                    int(parts[3]),
                    int(parts[4]),
                ]

            except ValueError:
                return

            msg = Int64MultiArray()

            # Ordering:
            # [FL, FR, RL, RR]
            msg.data = ticks

            self.encoder_pub.publish(
                msg
            )

            self.encoder_packets += 1

            return

        # Useful Pico startup/debug messages
        if line in (
            "PICO_READY",
            "PONG",
        ):

            self.get_logger().info(
                f"Pico: {line}"
            )

    # ========================================================
    # SHUTDOWN
    # ========================================================

    def destroy_node(self):

        try:

            self.write_line(
                "STOP"
            )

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
