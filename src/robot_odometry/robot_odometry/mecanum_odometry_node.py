#!/usr/bin/env python3

import math

import rclpy
from .safe_run import run_node
from rclpy.node import Node

from std_msgs.msg import Int64MultiArray

from nav_msgs.msg import Odometry

from geometry_msgs.msg import TransformStamped

from tf2_ros import TransformBroadcaster


class MecanumOdometry(Node):

    def __init__(self):
        super().__init__(
            "mecanum_odometry"
        )

        # ====================================================
        # ROBOT PARAMETERS
        # ====================================================

        # Measured on the robot, see calibration/wheel_2026-12/.
        # 4x count, matches firmware/pico (PIO quadrature).
        self.declare_parameter(
            "ticks_per_rev",
            7392.0,
        )

        # Effective diameter 99.6 mm (4 inch wheel under load)
        self.declare_parameter(
            "wheel_radius",
            0.0498,
        )

        # Wheel center left <-> right
        self.declare_parameter(
            "track_width",
            0.2855,
        )

        # Wheel center front <-> rear
        self.declare_parameter(
            "wheel_base",
            0.465,
        )

        # real sideways distance / distance the encoders report
        self.declare_parameter("strafe_scale_left", 0.893)
        self.declare_parameter("strafe_scale_right", 0.922)

        # ====================================================
        # ENCODER DIRECTION
        #
        # Change an individual value to -1 if that encoder
        # counts backwards relative to the robot convention.
        # ====================================================

        self.declare_parameter(
            "fl_dir",
            1,
        )

        self.declare_parameter(
            "fr_dir",
            1,
        )

        self.declare_parameter(
            "rl_dir",
            1,
        )

        self.declare_parameter(
            "rr_dir",
            1,
        )

        # ====================================================
        # ROS FRAMES / TOPICS
        # ====================================================

        # Largest plausible tick change between two messages (0 = disabled). A bigger jump means the
        # Pico rebooted / ENC_RESET happened / messages were lost: re-baseline instead of integrating
        # a phantom pose jump. Not a calibration value: full speed is ~270 ticks per 50 ms message.
        # shortcut: a reset within the first 4000 ticks (~0.17 m) still jumps, use a Pico boot id to close it.
        self.declare_parameter("max_delta_ticks", 4000)

        self.declare_parameter(
            "ticks_topic",
            "/wheel_encoder_ticks",
        )

        self.declare_parameter(
            "odom_topic",
            "/odom",
        )

        self.declare_parameter(
            "odom_frame",
            "odom",
        )

        self.declare_parameter(
            "base_frame",
            "base_link",
        )

        self.declare_parameter(
            "publish_tf",
            True,
        )

        # ====================================================
        # READ PARAMETERS
        # ====================================================

        self.ticks_per_rev = float(
            self.get_parameter(
                "ticks_per_rev"
            ).value
        )

        self.wheel_radius = float(
            self.get_parameter(
                "wheel_radius"
            ).value
        )

        self.track_width = float(
            self.get_parameter(
                "track_width"
            ).value
        )

        self.wheel_base = float(
            self.get_parameter(
                "wheel_base"
            ).value
        )

        self.fl_dir = int(
            self.get_parameter(
                "fl_dir"
            ).value
        )

        self.fr_dir = int(
            self.get_parameter(
                "fr_dir"
            ).value
        )

        self.rl_dir = int(
            self.get_parameter(
                "rl_dir"
            ).value
        )

        self.rr_dir = int(
            self.get_parameter(
                "rr_dir"
            ).value
        )

        self.ticks_topic = str(
            self.get_parameter(
                "ticks_topic"
            ).value
        )

        self.odom_topic = str(
            self.get_parameter(
                "odom_topic"
            ).value
        )

        self.odom_frame = str(
            self.get_parameter(
                "odom_frame"
            ).value
        )

        self.base_frame = str(
            self.get_parameter(
                "base_frame"
            ).value
        )

        self.publish_tf = bool(
            self.get_parameter(
                "publish_tf"
            ).value
        )

        self.strafe_scale_left = float(self.get_parameter("strafe_scale_left").value)
        self.strafe_scale_right = float(self.get_parameter("strafe_scale_right").value)

        # ====================================================
        # GEOMETRY
        # ====================================================

        self.max_delta_ticks = int(
            self.get_parameter("max_delta_ticks").value
        )

        self.half_track = (
            self.track_width / 2.0
        )

        self.half_wheelbase = (
            self.wheel_base / 2.0
        )

        self.rotation_radius = (
            self.half_track
            + self.half_wheelbase
        )

        self.meters_per_tick = (
            2.0
            * math.pi
            * self.wheel_radius
            / self.ticks_per_rev
        )

        # ====================================================
        # POSE STATE
        # ====================================================

        self.x = 0.0
        self.y = 0.0
        self.theta = 0.0

        self.previous_ticks = None
        self.previous_time = None

        # ====================================================
        # ROS
        # ====================================================

        self.odom_pub = (
            self.create_publisher(
                Odometry,
                self.odom_topic,
                20,
            )
        )

        self.tf_broadcaster = (
            TransformBroadcaster(
                self
            )
        )

        self.encoder_sub = (
            self.create_subscription(
                Int64MultiArray,
                self.ticks_topic,
                self.encoder_callback,
                50,
            )
        )

        self.get_logger().info(
            "=============================================="
        )

        self.get_logger().info(
            " MECANUM ENCODER ODOMETRY READY"
        )

        self.get_logger().info(
            f" ticks/rev       : "
            f"{self.ticks_per_rev:.1f}"
        )

        self.get_logger().info(
            f" wheel radius    : "
            f"{self.wheel_radius:.4f} m"
        )

        self.get_logger().info(
            f" track width     : "
            f"{self.track_width:.3f} m"
        )

        self.get_logger().info(
            f" wheel base      : "
            f"{self.wheel_base:.3f} m"
        )

        self.get_logger().info(
            f" Lx + Ly         : "
            f"{self.rotation_radius:.3f} m"
        )

        self.get_logger().info(
            f" meters/tick     : "
            f"{self.meters_per_tick:.7f} m"
        )

        self.get_logger().info(
            f" ticks topic     : "
            f"{self.ticks_topic}"
        )

        self.get_logger().info(
            f" odom topic      : "
            f"{self.odom_topic}"
        )

        self.get_logger().info(
            f" TF              : "
            f"{self.odom_frame} -> "
            f"{self.base_frame}"
        )

        self.get_logger().info(
            "=============================================="
        )

    # ========================================================
    # ANGLE NORMALIZATION
    # ========================================================

    @staticmethod
    def normalize_angle(angle):

        return math.atan2(
            math.sin(angle),
            math.cos(angle),
        )

    # ========================================================
    # ENCODER CALLBACK
    # ========================================================

    def encoder_callback(self, msg):

        if len(msg.data) != 4:

            self.get_logger().warning(
                "Expected 4 encoder values: "
                "[FL, FR, RL, RR]"
            )

            return

        raw_ticks = [
            int(msg.data[0]),
            int(msg.data[1]),
            int(msg.data[2]),
            int(msg.data[3]),
        ]

        now = self.get_clock().now()

        # First encoder packet is our reference point.
        if self.previous_ticks is None:

            self.previous_ticks = raw_ticks
            self.previous_time = now

            self.publish_odometry(
                now,
                0.0,
                0.0,
                0.0,
            )

            return

        # ====================================================
        # DELTA TICKS
        # ====================================================

        delta_ticks = [
            raw_ticks[i]
            - self.previous_ticks[i]
            for i in range(4)
        ]

        self.previous_ticks = raw_ticks

        if (
            self.max_delta_ticks > 0
            and max(abs(d) for d in delta_ticks) > self.max_delta_ticks
        ):
            self.get_logger().warning(
                f"Encoder jump {delta_ticks} exceeds {self.max_delta_ticks} ticks; "
                "re-baselining (Pico reset or lost messages?)",
                throttle_duration_sec=2.0,
            )
            self.previous_time = now
            return

        # Apply encoder polarity correction.
        dt_fl = (
            delta_ticks[0]
            * self.fl_dir
        )

        dt_fr = (
            delta_ticks[1]
            * self.fr_dir
        )

        dt_rl = (
            delta_ticks[2]
            * self.rl_dir
        )

        dt_rr = (
            delta_ticks[3]
            * self.rr_dir
        )

        # ====================================================
        # TICKS -> METERS
        # ====================================================

        d_fl = (
            dt_fl
            * self.meters_per_tick
        )

        d_fr = (
            dt_fr
            * self.meters_per_tick
        )

        d_rl = (
            dt_rl
            * self.meters_per_tick
        )

        d_rr = (
            dt_rr
            * self.meters_per_tick
        )

        # ====================================================
        # MECANUM FORWARD KINEMATICS
        #
        # Matches our motor mixer:
        #
        # FL = x - y - z
        # FR = x + y + z
        # RL = x + y - z
        # RR = x - y + z
        #
        # ROS convention:
        #
        # +X forward
        # +Y left
        # +Z yaw CCW / left turn
        # ====================================================

        dx_body = (
            d_fl
            + d_fr
            + d_rl
            + d_rr
        ) / 4.0

        dy_body = (
            -d_fl
            + d_fr
            + d_rl
            - d_rr
        ) / 4.0

        dy_body *= (
            self.strafe_scale_left
            if dy_body > 0
            else self.strafe_scale_right
        )

        dtheta = (
            -d_fl
            + d_fr
            - d_rl
            + d_rr
        ) / (
            4.0
            * self.rotation_radius
        )

        # ====================================================
        # INTEGRATE BODY MOTION INTO ODOM FRAME
        #
        # Use midpoint heading for better integration
        # while turning.
        # ====================================================

        theta_mid = (
            self.theta
            + dtheta / 2.0
        )

        dx_world = (
            dx_body
            * math.cos(theta_mid)
            -
            dy_body
            * math.sin(theta_mid)
        )

        dy_world = (
            dx_body
            * math.sin(theta_mid)
            +
            dy_body
            * math.cos(theta_mid)
        )

        self.x += dx_world
        self.y += dy_world

        self.theta = (
            self.normalize_angle(
                self.theta
                + dtheta
            )
        )

        # ====================================================
        # VELOCITY
        # ====================================================

        dt_seconds = (
            now - self.previous_time
        ).nanoseconds / 1e9

        self.previous_time = now

        if dt_seconds <= 0.0:

            vx = 0.0
            vy = 0.0
            wz = 0.0

        else:

            vx = (
                dx_body
                / dt_seconds
            )

            vy = (
                dy_body
                / dt_seconds
            )

            wz = (
                dtheta
                / dt_seconds
            )

        # ====================================================
        # PUBLISH
        # ====================================================

        self.publish_odometry(
            now,
            vx,
            vy,
            wz,
        )

    # ========================================================
    # ODOM + TF
    # ========================================================

    def publish_odometry(
        self,
        stamp,
        vx,
        vy,
        wz,
    ):

        qz = math.sin(
            self.theta / 2.0
        )

        qw = math.cos(
            self.theta / 2.0
        )

        # ====================================================
        # /odom
        # ====================================================

        odom = Odometry()

        odom.header.stamp = (
            stamp.to_msg()
        )

        odom.header.frame_id = (
            self.odom_frame
        )

        odom.child_frame_id = (
            self.base_frame
        )

        odom.pose.pose.position.x = (
            float(self.x)
        )

        odom.pose.pose.position.y = (
            float(self.y)
        )

        odom.pose.pose.position.z = 0.0

        odom.pose.pose.orientation.x = 0.0
        odom.pose.pose.orientation.y = 0.0
        odom.pose.pose.orientation.z = qz
        odom.pose.pose.orientation.w = qw

        odom.twist.twist.linear.x = (
            float(vx)
        )

        odom.twist.twist.linear.y = (
            float(vy)
        )

        odom.twist.twist.angular.z = (
            float(wz)
        )

        # Wheel-only mecanum odometry has noticeable
        # lateral / yaw uncertainty due to roller slip.

        odom.pose.covariance[0] = 0.02
        odom.pose.covariance[7] = 0.05
        odom.pose.covariance[14] = 999.0
        odom.pose.covariance[21] = 999.0
        odom.pose.covariance[28] = 999.0
        odom.pose.covariance[35] = 0.08

        odom.twist.covariance[0] = 0.03
        odom.twist.covariance[7] = 0.08
        odom.twist.covariance[14] = 999.0
        odom.twist.covariance[21] = 999.0
        odom.twist.covariance[28] = 999.0
        odom.twist.covariance[35] = 0.10

        self.odom_pub.publish(
            odom
        )

        # ====================================================
        # TF odom -> base_link
        # ====================================================

        if self.publish_tf:

            transform = (
                TransformStamped()
            )

            transform.header.stamp = (
                stamp.to_msg()
            )

            transform.header.frame_id = (
                self.odom_frame
            )

            transform.child_frame_id = (
                self.base_frame
            )

            transform.transform.translation.x = (
                float(self.x)
            )

            transform.transform.translation.y = (
                float(self.y)
            )

            transform.transform.translation.z = 0.0

            transform.transform.rotation.x = 0.0
            transform.transform.rotation.y = 0.0
            transform.transform.rotation.z = qz
            transform.transform.rotation.w = qw

            self.tf_broadcaster.sendTransform(
                transform
            )


def main(args=None):
    run_node(MecanumOdometry, args=args)


if __name__ == "__main__":
    main()
