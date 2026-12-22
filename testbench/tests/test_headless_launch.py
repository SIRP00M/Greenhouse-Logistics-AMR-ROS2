"""Headless launch with HARDWARE SUBSTITUTES (mock Pico on a PTY, synthetic scan/detections from the testbench).

Evidence class: SIMULATED. This proves the launch graph, parameters, node wiring and clean shutdown.
It does NOT verify the sllidar_ros2 driver, the real camera, USB serial behaviour or Pi 5 performance.
"""
import os, pathlib, signal, subprocess, time
import pytest
from geometry_msgs.msg import Twist
from std_msgs.msg import String
from diagnostic_msgs.msg import DiagnosticStatus
from amr_testbench.mock_pico import MockPico, MockConfig, Faults
from ros_helpers import Bench, Proc, wait_for
from test_integration_perception import Feeder, make_scan, make_person

LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)
LINK = "/tmp/amr_mock_pico_launch"
# matches only installed node executables (install/<pkg>/lib/<pkg>/<exe>), not wrapper/pytest command lines that merely
# mention a test file name (that caused a false positive when run right after test_integration_serial_bridge.py)
PATTERN = "/lib/(greenhouse_vision|pico_motor_bridge|amr_diagnostics|robot_odometry)/"


@pytest.fixture
def stack(tmp_path):
    mock = MockPico(MockConfig(link=LINK), Faults()); mock.start()
    b = Bench()
    b.record(Twist, "/cmd_vel"); b.record(String, "/control_mode"); b.record(String, "/follow_state")
    b.record(DiagnosticStatus, "/pico_status"); b.record(DiagnosticStatus, "/follower_status")
    f = Feeder(b)
    pre = set(subprocess.run(["pgrep", "-f", PATTERN], capture_output=True, text=True).stdout.split())
    assert not pre, f"node processes leaked by an earlier test/run: {pre}"   # leaks are never excused
    p = Proc(["ros2", "launch", "greenhouse_vision", "simulation.launch.py", f"pico_port:={LINK}",
              "research_logger:=true", f"log_dir:={tmp_path}"], LOGDIR / "headless_launch.log")
    yield mock, b, f, p, tmp_path, pre
    f.stop(); p.interrupt(15); b.close(); mock.stop()


def test_headless_launch_wires_the_graph_and_shuts_down_clean(stack):
    mock, b, f, p, logdir, pre = stack
    f.scan = make_scan([(0.0, 6.0, 3.0)]); f.person = make_person()
    assert wait_for(lambda: b.last("/pico_status") is not None and b.last("/follower_status") is not None, 20), \
        "bridge/follower diagnostics never appeared"
    assert wait_for(lambda: b.last("/control_mode") is not None and b.last("/control_mode").data == "AUTO", 10)
    # the bridge got the explicit pico_port (the legacy launch silently ignored it as 'serial_port')
    assert wait_for(lambda: {k.key: k.value for k in b.last("/pico_status").values}["link_state"] == "ONLINE", 5)
    # follower -> bridge -> mock Pico: motion reaches the (simulated) firmware
    assert wait_for(lambda: any(any(c) for _, c in mock.motor_cmds), 15), "no MOTOR command reached the mock Pico"
    # no GUI/RViz process in a headless launch
    ps = subprocess.run(["ps", "-eo", "comm"], capture_output=True, text=True).stdout
    assert "rviz2" not in ps
    # Shutdown: zero command reaches the Pico, everything exits
    n = len(mock.rx_lines)
    rc = p.interrupt(15)
    assert rc is not None, "launch did not terminate (SIGKILL needed)"
    tail = [l.strip() for _, l in mock.rx_lines[n:]]
    assert "STOP" in tail, f"no STOP after shutdown: {tail[-5:]}"
    assert b.last("/cmd_vel").linear.x == 0
    time.sleep(1.0)
    left = subprocess.run(["pgrep", "-f", PATTERN], capture_output=True, text=True).stdout.split()
    assert not [pid for pid in left if pid != str(os.getpid())], f"orphan processes: {left}"
    # research logger produced a SIMULATED-class run with a manifest
    runs = list((logdir / "sim").glob("*/manifest.json"))
    assert runs, f"no sim run directory under {logdir}"
    import json; m = json.loads(runs[0].read_text())
    assert m["data_provenance"] == "SIMULATED" and m["physical_hardware"] is False and "ended_utc" in m


def test_logger_refuses_to_label_sim_as_greenhouse(tmp_path):
    r = subprocess.run(["ros2", "run", "amr_diagnostics", "research_logger", "--ros-args",
                        "-p", "result_class:=greenhouse", "-p", f"output_dir:={tmp_path}"],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode != 0 and "hardware_confirmed" in r.stderr + r.stdout
