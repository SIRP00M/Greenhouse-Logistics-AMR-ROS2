"""Original (unmodified) pico_motor_bridge <-> Mock Pico over PTY.  Evidence class: SIMULATED, host-side only.
These tests do NOT validate Pico-side watchdog/failsafe on real hardware."""
import time, pathlib, pytest
from geometry_msgs.msg import Twist
from std_msgs.msg import Int64MultiArray, String
from amr_testbench.mock_pico import MockPico, MockConfig, Faults
from ros_helpers import Bench, Proc, wait_for

LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)


@pytest.fixture
def rig(request):
    mock = MockPico(MockConfig(), Faults())
    path = mock.start()
    b = Bench()
    b.record(Int64MultiArray, "/wheel_encoder_ticks"); b.record(String, "/control_mode")
    cmd = b.pub(Twist, "/cmd_vel")
    bridge = Proc(["ros2", "run", "pico_motor_bridge", "serial_bridge", "--ros-args", "-p", f"port:={path}"],
                  LOGDIR / f"bridge_{request.node.name}.log")
    assert wait_for(lambda: b.last("/control_mode") is not None, 8), "bridge never reported MODE"
    yield mock, b, cmd, bridge
    bridge.interrupt(); b.close(); mock.stop()


def twist(x=0.0, y=0.0, z=0.0):
    t = Twist(); t.linear.x, t.linear.y, t.angular.z = x, y, z
    return t


def drive(cmd, tw, secs, hz=20):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        cmd.publish(tw); time.sleep(1 / hz)


def test_handshake_mode_and_encoder_stream(rig):
    mock, b, cmd, bridge = rig
    assert b.last("/control_mode").data == "AUTO"
    n0 = len(b.msgs["/wheel_encoder_ticks"]); time.sleep(1.0)
    rate = len(b.msgs["/wheel_encoder_ticks"]) - n0
    assert 15 <= rate <= 25, f"ENC rate {rate} Hz (firmware ENC_REPORT_MS=50 => ~20 Hz)"


@pytest.mark.parametrize("tw,expected", [
    (twist(x=0.1), [446, 446, 446, 446]),
    (twist(y=0.1), [-500, 500, 500, -500]),                              # strafe scale: wheels turn further
    (twist(z=0.25), [-419, 419, -419, 419]),
    (twist(x=0.1, y=0.1), [-53, 946, 946, -53]),
    (twist(x=5.0), [1000, 1000, 1000, 1000]),                 # too fast for the wheels
    (twist(x=0.5, y=0.5, z=1.5), [-384, 1000, 306, 310]),     # one direction kept while scaled
])
def test_valid_motor_commands(rig, tw, expected):
    mock, b, cmd, bridge = rig
    t0 = time.monotonic(); drive(cmd, tw, 0.6)
    got = [c for t, c in mock.motor_cmds if t >= t0]
    assert got, "no MOTOR line reached the mock"
    assert all(max(abs(a - e) for a, e in zip(g, expected)) <= 1 for g in got[2:]), (got[-1], expected)


def test_cmd_vel_timeout_sends_stop(rig):
    mock, b, cmd, bridge = rig
    # >1 s: the bridge ignores commands during its 0.5 s resume hold-off after entering AUTO (K5 hardening)
    drive(cmd, twist(x=0.3), 1.2)
    t_last = time.monotonic(); n_stop = sum(1 for e in mock.events if e[1] == "stop_cmd")
    assert wait_for(lambda: sum(1 for e in mock.events if e[1] == "stop_cmd") > n_stop, 2.0)
    lat = [e[0] for e in mock.events if e[1] == "stop_cmd"][n_stop] - t_last
    assert 0.35 <= lat <= 0.9, f"host STOP latency {lat:.2f}s (cmd_timeout=0.5s + 50 ms tick)"
    assert max(abs(w) for w in mock.dt.w) >= 0 and (time.sleep(1.0) or max(abs(w) for w in mock.dt.w) < 0.05)


def test_no_motor_lines_when_not_auto(rig):
    mock, b, cmd, bridge = rig
    mock.set_mode("MANUAL"); assert wait_for(lambda: b.last("/control_mode").data == "MANUAL", 2)
    n = len(mock.motor_cmds); drive(cmd, twist(x=0.3), 0.6)
    assert len(mock.motor_cmds) == n, "bridge must not send MOTOR unless Pico reports AUTO"


def test_malformed_pico_output_does_not_crash_and_recovers(rig):
    mock, b, cmd, bridge = rig
    mock.faults.malformed_tx_prob = 1.0; time.sleep(1.0)
    assert bridge.alive()
    mock.faults.malformed_tx_prob = 0.0; t0 = time.monotonic(); time.sleep(0.6)
    assert len(b.since("/wheel_encoder_ticks", t0)) >= 5


def test_delayed_pico_output(rig):
    mock, b, cmd, bridge = rig
    mock.faults.delay_tx_ms = 400; time.sleep(0.8); t0 = time.monotonic()
    time.sleep(1.0)
    assert len(b.since("/wheel_encoder_ticks", t0)) >= 10 and bridge.alive()


def _motor_after(mock, t0):
    return [c for t, c in mock.motor_cmds if t >= t0]


def test_pico_silent_enters_fault_cancels_motion_and_pings(rig):
    """K5 regression: Pico silence => PING probes, LINK_FAULT, STOP, and NO further MOTOR lines."""
    mock, b, cmd, bridge = rig
    drive(cmd, twist(x=0.3), 1.2)
    assert _motor_after(mock, time.monotonic() - 0.5), "precondition: bridge was driving"
    mock.faults.silent = True; t0 = time.monotonic()
    drive(cmd, twist(x=0.3), 2.0)                       # ROS keeps asking for motion
    assert any(l.strip() == "PING" for t, l in mock.rx_lines if t >= t0), "no heartbeat PING while silent"
    assert wait_for(lambda: b.last("/control_mode").data == "LINK_FAULT", 1.0)
    t_fault = time.monotonic()
    drive(cmd, twist(x=0.3), 1.0)
    assert not _motor_after(mock, t_fault), "MOTOR written to a silent Pico after the fault"
    assert bridge.alive()


def test_recovery_never_replays_stale_command(rig):
    mock, b, cmd, bridge = rig
    drive(cmd, twist(x=0.3), 1.2)
    mock.faults.silent = True
    drive(cmd, twist(x=0.3), 1.6)                       # fault declared while commands still flow
    drive(cmd, twist(x=0.3), 0.0)
    time.sleep(0.2); mock.faults.silent = False; t_back = time.monotonic()
    assert wait_for(lambda: b.last("/control_mode").data == "AUTO", 3.0), "link did not recover"
    time.sleep(1.2)                                     # NO new /cmd_vel published after recovery
    assert not [c for c in _motor_after(mock, t_back) if any(c)], "old command replayed after recovery"
    drive(cmd, twist(x=0.3), 1.5)                       # a fresh command works again
    assert any(c[0] > 0 for c in _motor_after(mock, t_back + 1.2))


def test_unconfigured_mode_never_drives(rig):
    """New firmware reports MODE UNCONFIGURED until the CH9 mapping is confirmed: bridge must not drive."""
    mock, b, cmd, bridge = rig
    mock.set_mode("UNCONFIGURED")
    assert wait_for(lambda: b.last("/control_mode").data == "UNCONFIGURED", 2.0)
    t0 = time.monotonic(); drive(cmd, twist(x=0.4), 1.0)
    assert not _motor_after(mock, t0)


def test_serial_port_disappears_bridge_survives_and_reports_fault(rig):
    mock, b, cmd, bridge = rig
    drive(cmd, twist(x=0.3), 0.6)
    mock.stop()                                         # PTY closed: read/write errors
    assert wait_for(lambda: b.last("/control_mode").data == "LINK_FAULT", 3.0)
    time.sleep(2.0)
    assert bridge.alive(), "bridge crashed on a vanished port"


def test_bridge_publishes_pico_status_diagnostics(rig):
    from diagnostic_msgs.msg import DiagnosticStatus
    mock, b, cmd, bridge = rig
    b.record(DiagnosticStatus, "/pico_status")
    assert wait_for(lambda: b.last("/pico_status") is not None, 3.0)
    kv = {k.key: k.value for k in b.last("/pico_status").values}
    assert kv["link_state"] == "ONLINE" and kv["control_mode"] == "AUTO" and int(kv["rx_valid_lines"]) > 0


def test_dropped_commands_still_bounded_by_firmware_timeout_model(rig):
    mock, b, cmd, bridge = rig
    drive(cmd, twist(x=0.3), 0.4)
    mock.faults.drop_rx_prob = 1.0
    drive(cmd, twist(x=0.3), 1.2)
    assert any(e[1] == "auto_timeout_stop" for e in mock.events), "mock firmware model must stop when commands stop arriving"
    assert max(abs(w) for w in mock.dt.w) < 0.05


def test_shutdown_sends_stop(rig):
    mock, b, cmd, bridge = rig
    drive(cmd, twist(x=0.3), 0.5)
    n = len(mock.rx_lines); rc = bridge.interrupt()
    tail = [l for _, l in mock.rx_lines[n:]]
    assert rc is not None, "bridge did not exit on SIGINT"
    assert "STOP" in [l.strip() for l in tail], f"no STOP on shutdown; tail={tail[-3:]}"
