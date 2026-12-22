import pytest
from amr_testbench.backend import SimBackend


def test_sim_backend_drives_and_times_out_and_is_labelled_simulated():
    b = SimBackend(); assert b.state().mode == "DISCONNECTED"; b.connect()
    b.send_velocity(0.3, 0, 0); b.step(0.3)
    s = b.state(); assert s.source == "SIMULATED" and s.pose[0] > 0.02 and all(t > 0 for t in s.wheel_ticks)
    x = s.pose[0]; b.step(2.0)                         # no new command => bridge-style timeout stop
    s2 = b.state(); b.step(1.0)
    assert b.state().pose[0] == pytest.approx(s2.pose[0], abs=1e-3) and s2.pose[0] > x


def test_commands_ignored_when_disconnected():
    b = SimBackend(); b.send_velocity(0.3, 0, 0); b.step(1.0); assert b.state().pose == (0.0, 0.0, 0.0)
