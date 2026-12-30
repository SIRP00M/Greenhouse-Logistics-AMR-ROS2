#!/usr/bin/env python3
"""OPTIONAL desktop visualization (starts RViz via sllidar_ros2 view_* launch). Never used on the headless robot.
Requires rviz2 and a display."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare

from greenhouse_vision.devices import AUTO, find_lidar


def _lidar_view(context):
    port = LaunchConfiguration("lidar_port").perform(context)
    return [IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            PathJoinSubstitution([FindPackageShare("sllidar_ros2"), "launch", "view_sllidar_c1_launch.py"])
        ),
        launch_arguments={"serial_port": find_lidar() if port == AUTO else port}.items(),
    )]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("lidar_port", default_value="auto"),
        OpaqueFunction(function=_lidar_view),
    ])
