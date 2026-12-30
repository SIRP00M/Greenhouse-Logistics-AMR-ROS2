"""A Pico reset (counters back to 0) must not teleport the pose. The robot drives 0.8 m, then the Pico reboots."""
from types import SimpleNamespace

import pytest

import rclpy
from robot_odometry.mecanum_odometry_node import MecanumOdometry


def test_pico_reset_keeps_pose():
    rclpy.init()
    node = MecanumOdometry()          # real defaults: the threshold itself is under test
    try:
        def send(ticks):
            node.encoder_callback(SimpleNamespace(data=[ticks] * 4))

        for ticks in range(0, 18901, 450):
            send(ticks)
        before = node.x
        assert before == pytest.approx(0.800, abs=0.01)
        send(0)
        assert node.x == before
        send(450)
        assert node.x > before
    finally:
        node.destroy_node()
        rclpy.shutdown()
