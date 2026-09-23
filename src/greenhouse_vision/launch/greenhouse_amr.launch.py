#!/usr/bin/env python3

from launch import LaunchDescription

from launch.actions import (
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    TimerAction,
    RegisterEventHandler,
    EmitEvent,
)

from launch.conditions import IfCondition

from launch.event_handlers import OnProcessExit

from launch.events import Shutdown

from launch.launch_description_sources import (
    PythonLaunchDescriptionSource,
)

from launch.substitutions import (
    LaunchConfiguration,
    PathJoinSubstitution,
)

from launch_ros.actions import Node

from launch_ros.substitutions import FindPackageShare


def generate_launch_description():

    # =========================================================
    # LAUNCH ARGUMENTS
    # =========================================================

    camera_device_arg = DeclareLaunchArgument(
        "camera_device",
        default_value="/dev/video2",
        description=(
            "Camera device. "
            "Laptop C922 = /dev/video2, "
            "RPi5 C922 usually = /dev/video0"
        ),
    )

    lidar_port_arg = DeclareLaunchArgument(
        "lidar_port",
        default_value="/dev/ttyUSB0",
        description="RPLIDAR serial port",
    )

    pico_port_arg = DeclareLaunchArgument(
        "pico_port",
        default_value="/dev/ttyACM0",
        description="Pico serial port",
    )

    target_distance_arg = DeclareLaunchArgument(
        "target_distance",
        default_value="1.5",
        description="Desired following distance in meters",
    )

    lidar_offset_arg = DeclareLaunchArgument(
        "lidar_angle_offset_deg",
        default_value="180.0",
        description=(
            "Our LiDAR is mounted front/back reversed"
        ),
    )

    robot_half_width_arg = DeclareLaunchArgument(
        "robot_half_width",
        default_value="0.20",
        description=(
            "Half robot width in meters"
        ),
    )

    side_clearance_arg = DeclareLaunchArgument(
        "side_clearance",
        default_value="0.10",
        description=(
            "Desired side clearance from robot body"
        ),
    )

    start_motor_arg = DeclareLaunchArgument(
        "start_motor",
        default_value="true",
        description=(
            "Start Pico motor bridge automatically"
        ),
    )

    # =========================================================
    # LAUNCH CONFIGURATIONS
    # =========================================================

    camera_device = LaunchConfiguration(
        "camera_device"
    )

    lidar_port = LaunchConfiguration(
        "lidar_port"
    )

    pico_port = LaunchConfiguration(
        "pico_port"
    )

    target_distance = LaunchConfiguration(
        "target_distance"
    )

    lidar_offset = LaunchConfiguration(
        "lidar_angle_offset_deg"
    )

    robot_half_width = LaunchConfiguration(
        "robot_half_width"
    )

    side_clearance = LaunchConfiguration(
        "side_clearance"
    )

    start_motor = LaunchConfiguration(
        "start_motor"
    )

    # =========================================================
    # RPLIDAR C1
    # =========================================================

    # This includes the same launch we have already used manually:
    #
    # ros2 launch sllidar_ros2 view_sllidar_c1_launch.py
    #
    # SLAMTEC provides this C1 launch file.
    # It may also start RViz depending on the driver package.
    # =========================================================

    lidar_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            PathJoinSubstitution(
                [
                    FindPackageShare(
                        "sllidar_ros2"
                    ),
                    "launch",
                    "view_sllidar_c1_launch.py",
                ]
            )
        ),
        launch_arguments={
            "serial_port": lidar_port,
        }.items(),
    )

    # =========================================================
    # YOLO PERSON DETECTOR
    # =========================================================

    person_detector = Node(
        package="greenhouse_vision",
        executable="person_detector",
        name="person_detector",

        output="screen",
        emulate_tty=True,

        parameters=[
            {
                "device": camera_device,

                "width": 640,
                "height": 480,
                "camera_fps": 30.0,

                "imgsz": 320,
                "conf": 0.35,

                "target_fps": 10.0,

                "target_strategy": "largest",
            }
        ],
    )

    # =========================================================
    # CAMERA + LIDAR + OBSTACLE AVOIDANCE FUSION
    # =========================================================

    person_follower_fusion = Node(
        package="greenhouse_vision",
        executable="person_follower_fusion",
        name="person_follower_fusion",

        output="screen",
        emulate_tty=True,

        parameters=[
            {
                # ---------------------------------------------
                # Person following
                # ---------------------------------------------

                "target_distance":
                    target_distance,

                "distance_deadband":
                    0.20,

                "camera_hfov_deg":
                    70.0,

                "lidar_angle_offset_deg":
                    lidar_offset,

                "target_sector_deg":
                    6.0,

                # ---------------------------------------------
                # Camera tracking
                # ---------------------------------------------

                "horizontal_deadband":
                    0.07,

                "forward_enable_error":
                    0.28,

                "kp_angular":
                    1.5,

                "max_angular":
                    0.80,

                # ---------------------------------------------
                # Distance controller
                # ---------------------------------------------

                "kp_distance":
                    0.35,

                "min_linear":
                    0.20,

                "max_linear":
                    0.30,

                # ---------------------------------------------
                # Robot physical size
                # ---------------------------------------------

                "robot_half_width":
                    robot_half_width,

                "side_clearance":
                    side_clearance,

                # ---------------------------------------------
                # Obstacle avoidance
                # ---------------------------------------------

                "avoid_trigger_distance":
                    0.80,

                "avoid_release_distance":
                    1.00,

                "emergency_stop_distance":
                    0.30,

                "avoid_strafe_speed":
                    0.20,

                "avoid_max_angular":
                    0.35,

                # ---------------------------------------------
                # Person lost / search
                # ---------------------------------------------

                "search_timeout":
                    6.0,

                "search_angular":
                    0.45,

                # ---------------------------------------------
                # Failsafe
                # ---------------------------------------------

                "min_confidence":
                    0.35,

                "detection_timeout":
                    0.50,

                "scan_timeout":
                    0.40,

                "control_rate":
                    20.0,
            }
        ],
    )

    # =========================================================
    # PICO MOTOR BRIDGE
    # =========================================================

    # Currently our bridge usually uses /dev/ttyACM0 by default.
    #
    # We pass serial_port only if the bridge supports the
    # parameter. If your serial_bridge does NOT declare it,
    # remove this parameters block.
    # =========================================================

    pico_bridge = Node(
        package="pico_motor_bridge",
        executable="serial_bridge",
        name="pico_motor_bridge",

        output="screen",
        emulate_tty=True,

        condition=IfCondition(
            start_motor
        ),

        parameters=[
            {
                "serial_port":
                    pico_port,
            }
        ],
    )

    # =========================================================
    # STARTUP DELAYS
    # =========================================================
    #
    # 0 sec  -> LiDAR
    # 1 sec  -> YOLO
    # 3 sec  -> Fusion
    # 5 sec  -> Motors
    #
    # This gives sensors time to come alive before motors.
    # =========================================================

    detector_delayed = TimerAction(
        period=1.0,
        actions=[
            person_detector
        ],
    )

    fusion_delayed = TimerAction(
        period=3.0,
        actions=[
            person_follower_fusion
        ],
    )

    motor_delayed = TimerAction(
        period=5.0,
        actions=[
            pico_bridge
        ],
    )

    # =========================================================
    # SAFETY
    # =========================================================
    #
    # If detector or fusion crashes,
    # shut down the whole launch.
    #
    # Pico failsafe should then stop motors.
    # =========================================================

    detector_exit_handler = (
        RegisterEventHandler(
            OnProcessExit(
                target_action=person_detector,

                on_exit=[
                    EmitEvent(
                        event=Shutdown(
                            reason=(
                                "Person detector exited"
                            )
                        )
                    )
                ],
            )
        )
    )

    fusion_exit_handler = (
        RegisterEventHandler(
            OnProcessExit(
                target_action=person_follower_fusion,

                on_exit=[
                    EmitEvent(
                        event=Shutdown(
                            reason=(
                                "Follower fusion exited"
                            )
                        )
                    )
                ],
            )
        )
    )

    # =========================================================
    # LAUNCH DESCRIPTION
    # =========================================================

    return LaunchDescription(
        [
            # ---------------------------------------------
            # Arguments
            # ---------------------------------------------

            camera_device_arg,
            lidar_port_arg,
            pico_port_arg,

            target_distance_arg,
            lidar_offset_arg,

            robot_half_width_arg,
            side_clearance_arg,

            start_motor_arg,

            # ---------------------------------------------
            # Safety handlers
            # ---------------------------------------------

            detector_exit_handler,
            fusion_exit_handler,

            # ---------------------------------------------
            # Start system
            # ---------------------------------------------

            lidar_launch,

            detector_delayed,

            fusion_delayed,

            motor_delayed,
        ]
    )
