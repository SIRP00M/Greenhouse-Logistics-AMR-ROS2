# flake8: noqa: Q000  (this project uses double-quoted strings)
"""Bad input must never become motion or a phantom wheel speed."""
import math
from types import SimpleNamespace

from geometry_msgs.msg import Twist

from pico_motor_bridge.encoder_velocity import EncoderVelocity
from pico_motor_bridge.serial_bridge import PicoMotorBridge

import pytest


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("part,axis", [("linear", "x"), ("linear", "y"), ("angular", "z")])
def test_non_finite_cmd_vel_stops(bad, part, axis):
    bridge = PicoMotorBridge.__new__(PicoMotorBridge)
    bridge.max_command = 1000
    bridge.max_linear_x = bridge.max_linear_y = 0.5
    bridge.max_angular_z = 1.5
    bridge.wheel_radius, bridge.track_width, bridge.wheel_base = 0.0498, 0.2855, 0.465
    bridge.strafe_scale_left = bridge.strafe_scale_right = 1.0
    bridge.max_wheel_rad_s = 4.5
    bridge.get_logger = lambda: SimpleNamespace(error=lambda *args, **kwargs: None)

    good = Twist()
    good.linear.x = 0.1
    bridge.cmd_callback(good)
    assert bridge.calculate_motor_commands() == [446] * 4

    msg = Twist()
    msg.linear.x = 0.1
    setattr(getattr(msg, part), axis, bad)
    bridge.cmd_callback(msg)
    assert bridge.calculate_motor_commands() == [0] * 4


def test_pico_reset_gives_no_speed_spike():
    node = EncoderVelocity.__new__(EncoderVelocity)
    node.ticks_per_rev = 1800.0
    node.max_delta_ticks = 1000
    node.last_ticks, node.last_time = [4500] * 4, 0.0
    published = []
    node.rpm_pub = node.rad_pub = SimpleNamespace(publish=published.append)

    node.encoder_callback(SimpleNamespace(data=[0] * 4))
    assert published == [] and node.last_ticks == [0] * 4

    node.last_time -= 0.05
    node.encoder_callback(SimpleNamespace(data=[100] * 4))
    assert len(published) == 2
