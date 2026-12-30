"""SLAM on top of a running LiDAR: the laser transform plus slam_toolbox (publishes /map and map -> odom).

handheld:=true is for carrying the LiDAR without the robot: odom -> base_link is fixed and only scan
matching moves the pose. With the robot, mecanum_odometry publishes odom -> base_link instead.
"""
import math

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def _setup(context):
    def value(name):
        return LaunchConfiguration(name).perform(context)

    def static_tf(child, parent, x="0", y="0", z="0", yaw="0"):
        return Node(package="tf2_ros", executable="static_transform_publisher", name=f"tf_{child}",
                    arguments=["--x", x, "--y", y, "--z", z, "--yaw", yaw,
                               "--frame-id", parent, "--child-frame-id", child])

    handheld = value("handheld").lower() == "true"
    # same convention as the follower: robot angle = scan angle - offset
    yaw = str(-math.radians(float(value("lidar_angle_offset_deg"))))
    nodes = [static_tf("laser", "base_link", value("lidar_x"), value("lidar_y"), value("lidar_z"), yaw)]
    if handheld:
        nodes.append(static_tf("base_link", "odom"))
    params = PathJoinSubstitution([FindPackageShare("greenhouse_vision"), "config",
                                   "slam_handheld.yaml" if handheld else "slam.yaml"])
    nodes.append(IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            PathJoinSubstitution([FindPackageShare("slam_toolbox"), "launch", "online_async_launch.py"])),
        launch_arguments={"slam_params_file": params, "use_sim_time": "false"}.items(),
    ))
    return nodes


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("handheld", default_value="false"),
        DeclareLaunchArgument("lidar_angle_offset_deg", default_value="180.0"),
        # shortcut: not measured yet, set these to the LiDAR's place on the robot (metres from its centre)
        DeclareLaunchArgument("lidar_x", default_value="0.0"),
        DeclareLaunchArgument("lidar_y", default_value="0.0"),
        DeclareLaunchArgument("lidar_z", default_value="0.2"),
        OpaqueFunction(function=_setup),
    ])
