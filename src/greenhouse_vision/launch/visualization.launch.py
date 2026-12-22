#!/usr/bin/env python3
"""OPTIONAL desktop visualization (starts RViz via sllidar_ros2 view_* launch). Never used on the headless robot.
Requires rviz2 and a display."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("lidar_port", default_value="/dev/ttyUSB0"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([FindPackageShare("sllidar_ros2"), "launch", "view_sllidar_c1_launch.py"])
            ),
            launch_arguments={"serial_port": LaunchConfiguration("lidar_port")}.items(),
        ),
    ])
