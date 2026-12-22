#!/usr/bin/env python3
"""Simulation/test launch: production nodes with hardware substitutes (no LiDAR driver, no camera detector).
Scans and detections come from the testbench feeders and the Pico is a mock on a PTY (pico_port).
Results are SIMULATED and must never be filed as hardware data."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("pico_port", default_value="/tmp/amr_mock_pico0"),
        DeclareLaunchArgument("detector", default_value="false"),
        DeclareLaunchArgument("research_logger", default_value="false"),
        DeclareLaunchArgument("log_dir", default_value=""),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([FindPackageShare("greenhouse_vision"), "launch", "greenhouse_amr.launch.py"])
            ),
            launch_arguments={
                "profile": "simulation",
                "lidar_driver": "false",
                "detector": LaunchConfiguration("detector"),
                "pico_port": LaunchConfiguration("pico_port"),
                "research_logger": LaunchConfiguration("research_logger"),
                "result_class": "sim",          # simulated data can never be filed as greenhouse data
                "log_dir": LaunchConfiguration("log_dir"),
            }.items(),
        ),
    ])
