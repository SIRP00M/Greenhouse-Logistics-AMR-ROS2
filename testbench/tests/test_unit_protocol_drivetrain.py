import math
import pytest
from amr_testbench.protocol import parse_host_line
from amr_testbench.drivetrain import VirtualDrivetrain, DrivetrainConfig


def test_motor_parse_valid_and_clamp():
    assert parse_host_line("MOTOR 1 -2 3 4") == ("MOTOR", [1, -2, 3, 4])
    assert parse_host_line("motor 5000 -5000 0 0") == ("MOTOR", [1000, -1000, 0, 0])


@pytest.mark.parametrize("bad", ["", "MOTOR 1 2 3", "MOTOR 1 2 3 4 5", "MOTOR a b c d", "FOO", "MOTOR 1.5 2 3 4"])
def test_invalid_lines_ignored(bad):
    assert parse_host_line(bad) is None


def _run(dt, cmd, secs):
    dt.set_command(cmd)
    for _ in range(int(secs / 0.005)):
        dt.step(0.005)


def test_forward_ticks_positive_and_straight():
    d = VirtualDrivetrain(DrivetrainConfig(motor_lag_s=0))
    _run(d, [500] * 4, 1.0)
    assert all(t > 0 for t in d.ticks) and max(d.ticks) - min(d.ticks) <= 1
    assert d.x == pytest.approx(0.5 * 4.5 * 0.0498, rel=0.01) and abs(d.y) < 1e-6 and abs(d.theta) < 1e-6


def test_lateral_and_rotation_signs():
    d = VirtualDrivetrain(DrivetrainConfig(motor_lag_s=0))
    _run(d, [-500, 500, 500, -500], 1.0)           # bridge mix for +y
    assert d.y == pytest.approx(0.5 * 4.5 * 0.0498 * 0.893, rel=0.01) and abs(d.x) < 1e-6
    d = VirtualDrivetrain(DrivetrainConfig(motor_lag_s=0))
    _run(d, [-500, 500, -500, 500], 1.0)           # bridge mix for +z
    assert d.theta > 0 and abs(d.x) < 1e-6 and abs(d.y) < 1e-6


def test_directions_and_tpr_configurable():
    d = VirtualDrivetrain(DrivetrainConfig(motor_lag_s=0, encoder_dir=[1, -1, 1, -1], ticks_per_rev=360))
    _run(d, [1000] * 4, 1.0)
    assert d.ticks[0] > 0 > d.ticks[1]
    assert d.ticks[0] == pytest.approx(4.5 / (2 * math.pi) * 360, abs=2)


def test_stop_decays():
    d = VirtualDrivetrain()
    _run(d, [800] * 4, 1.0)
    d.stop()
    for _ in range(400):
        d.step(0.005)
    assert max(abs(w) for w in d.w) < 0.01
