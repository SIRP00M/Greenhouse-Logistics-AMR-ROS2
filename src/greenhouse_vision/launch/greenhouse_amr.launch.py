#!/usr/bin/env python3
"""Headless production launch (Ubuntu Server, no RViz / desktop needed).

Parameters are layered: config/base.yaml -> config/profiles/<profile>.yaml -> launch arguments below.
Optional visualization: visualization.launch.py. Software-only runs: simulation.launch.py.
Safety: if the detector, follower or Pico bridge exits, the whole launch shuts down (motors stop via the
bridge's STOP-on-shutdown and the Pico-side timeouts).
"""

from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    EmitEvent,
    IncludeLaunchDescription,
    OpaqueFunction,
    RegisterEventHandler,
    SetEnvironmentVariable,
    TimerAction,
)
from launch.conditions import IfCondition
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, TextSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

from greenhouse_vision.devices import AUTO, find_lidar


def _arg(name, default, description):
    return DeclareLaunchArgument(name, default_value=default, description=description)


def _lidar_driver(context):
    # Headless driver: sllidar_c1_launch.py (the view_* variants start RViz)
    port = LaunchConfiguration("lidar_port").perform(context)
    return [IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            PathJoinSubstitution([FindPackageShare("sllidar_ros2"), "launch", "sllidar_c1_launch.py"])
        ),
        launch_arguments={"serial_port": find_lidar() if port == AUTO else port}.items(),
    )]


def generate_launch_description():

    arguments = [
        _arg("profile", "pi5_standalone",
             "Runtime profile: pi5_standalone | windows_wsl_development | simulation"),
        _arg("camera_device", "auto", "Camera device; auto = first USB camera on any port"),
        _arg("lidar_port", "auto", "RPLIDAR serial port; auto = found by USB id on any port"),
        _arg("pico_port", "/dev/ttyACM0", "Pico serial port"),
        _arg("model_path", "", "NCNN model directory; empty = auto-resolve"),
        _arg("target_distance", "1.5", "Desired following distance in meters"),
        _arg("lidar_angle_offset_deg", "180.0", "LiDAR is mounted front/back reversed"),
        _arg("robot_half_width", "0.20", "Half robot width in meters"),
        _arg("side_clearance", "0.10", "Desired side clearance from robot body"),
        _arg("start_motor", "true", "Start the Pico motor bridge"),
        _arg("lidar_driver", "true", "Start the sllidar_ros2 driver (false when scans come from a test feeder)"),
        _arg("detector", "true", "Start the camera + YOLO person detector"),
        _arg("odometry", "true", "Start encoder velocity + mecanum odometry"),
        _arg("research_logger", "false", "Record research CSV logs (amr_diagnostics)"),
        _arg("result_class", "bench", "Log class: sim | bench | greenhouse (greenhouse needs hardware_confirmed)"),
        _arg("hardware_confirmed", "false", "Operator confirms real hardware (required for result_class:=greenhouse)"),
        _arg("log_dir", "", "Log directory; empty = ~/amr_logs"),
        _arg("run_label", "run", "Label appended to the run id"),
        _arg("mapping", "false", "Build a map with slam_toolbox (see mapping.launch.py)"),
        _arg("handheld", "false", "Mapping with the LiDAR carried by hand: no odometry"),
    ]

    profile = LaunchConfiguration("profile")

    share = FindPackageShare("greenhouse_vision")
    base_params = PathJoinSubstitution([share, "config", "base.yaml"])
    profile_params = PathJoinSubstitution(
        [share, "config", "profiles", [profile, TextSubstitution(text=".yaml")]]
    )

    # Thread hygiene: avoid CPU oversubscription from BLAS/OpenMP inside the detector process.
    # (No CPU affinity / real-time scheduling is forced; see docs before enabling.)
    environment = [
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("MKL_NUM_THREADS", "1"),
        SetEnvironmentVariable("NUMEXPR_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_WAIT_POLICY", "PASSIVE"),
    ]

    lidar_launch = OpaqueFunction(
        function=_lidar_driver,
        condition=IfCondition(LaunchConfiguration("lidar_driver")),
    )

    # model_path "" means auto-resolve (see resolve_model_path)
    detector_overrides = {"model_path": LaunchConfiguration("model_path")}

    person_detector = Node(
        package="greenhouse_vision",
        executable="person_detector",
        name="person_detector",
        output="screen",
        emulate_tty=True,
        parameters=[base_params, profile_params, detector_overrides,
                    {"device": LaunchConfiguration("camera_device"),
                     "lidar_angle_offset_deg": LaunchConfiguration("lidar_angle_offset_deg")}],
        condition=IfCondition(LaunchConfiguration("detector")),
    )

    follower = Node(
        package="greenhouse_vision",
        executable="person_follower_fusion",
        name="person_follower_fusion",
        output="screen",
        emulate_tty=True,
        parameters=[
            base_params,
            profile_params,
            {
                "target_distance": LaunchConfiguration("target_distance"),
                "lidar_angle_offset_deg": LaunchConfiguration("lidar_angle_offset_deg"),
                "robot_half_width": LaunchConfiguration("robot_half_width"),
                "side_clearance": LaunchConfiguration("side_clearance"),
            },
        ],
    )

    pico_bridge = Node(
        package="pico_motor_bridge",
        executable="serial_bridge",
        name="pico_motor_bridge",
        output="screen",
        emulate_tty=True,
        condition=IfCondition(LaunchConfiguration("start_motor")),
        parameters=[base_params, profile_params, {"port": LaunchConfiguration("pico_port")}],
    )

    odometry_nodes = [
        Node(package="pico_motor_bridge", executable="encoder_velocity", name="encoder_velocity",
             output="screen", condition=IfCondition(LaunchConfiguration("odometry"))),
        Node(package="robot_odometry", executable="mecanum_odometry", name="mecanum_odometry",
             output="screen", condition=IfCondition(LaunchConfiguration("odometry"))),
    ]

    research_logger = Node(
        package="amr_diagnostics",
        executable="research_logger",
        name="research_logger",
        output="screen",
        parameters=[{
            "result_class": LaunchConfiguration("result_class"),
            "hardware_confirmed": LaunchConfiguration("hardware_confirmed"),
            "run_label": LaunchConfiguration("run_label"),
            "profile": LaunchConfiguration("profile"),
            "output_dir": LaunchConfiguration("log_dir"),
        }],
        condition=IfCondition(LaunchConfiguration("research_logger")),
    )

    # Startup order: LiDAR -> detector (1 s) -> follower (3 s) -> motors (5 s)
    delayed = [
        TimerAction(period=1.0, actions=[person_detector]),
        TimerAction(period=3.0, actions=[follower]),
        TimerAction(period=5.0, actions=[pico_bridge] + odometry_nodes),
        TimerAction(period=1.0, actions=[research_logger]),
    ]

    mapping = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([share, "launch", "mapping.launch.py"])),
        launch_arguments={"handheld": LaunchConfiguration("handheld"),
                          "lidar_angle_offset_deg": LaunchConfiguration("lidar_angle_offset_deg")}.items(),
        condition=IfCondition(LaunchConfiguration("mapping")),
    )

    def shutdown_on_exit(node, reason):
        return RegisterEventHandler(
            OnProcessExit(target_action=node, on_exit=[EmitEvent(event=Shutdown(reason=reason))])
        )

    handlers = [
        shutdown_on_exit(person_detector, "Person detector exited"),
        shutdown_on_exit(follower, "Follower fusion exited"),
        shutdown_on_exit(pico_bridge, "Pico bridge exited"),
    ]

    return LaunchDescription(arguments + environment + handlers + [lidar_launch, mapping] + delayed)
