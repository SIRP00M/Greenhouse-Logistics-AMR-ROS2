"""Repeatable scenario playback into the original fusion follower + rosbag2 (mcap) record/replay. SIMULATED."""
import json, pathlib, subprocess, time, shutil, pytest
from geometry_msgs.msg import Twist
from std_msgs.msg import String
from amr_testbench.scenarios import ScenarioPlayer, SCENARIOS
from ros_helpers import Bench, Proc, wait_for

LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)


def run_scenario(request, name, secs):
    b = Bench(); b.record(Twist, "/cmd_vel"); b.record(String, "/follow_state")
    p = Proc(["ros2", "run", "greenhouse_vision", "person_follower_fusion"], LOGDIR / f"scn_{name}.log"); time.sleep(2.0)
    sp = ScenarioPlayer(b, name).start(); t0 = time.monotonic(); time.sleep(secs); sp.stop()
    seq = []
    for _, m in b.msgs["/follow_state"]:
        if not seq or seq[-1] != m.data: seq.append(m.data)
    cmds = [(round(t - t0, 2), c.linear.x, c.linear.y, c.angular.z) for t, c in b.msgs["/cmd_vel"]]
    p.interrupt(); b.close()
    return seq, cmds


def test_obstacle_appears_ahead_stops_forward_motion(request):
    seq, cmds = run_scenario(request, "obstacle_appears_ahead", 4.5)
    assert "FOLLOW" in seq and any(s in seq for s in ("EMERGENCY_STOP", "AVOID_LEFT", "AVOID_RIGHT")), seq
    late = [c for c in cmds if c[0] > 3.2]
    assert late and all(c[1] <= 1e-6 for c in late), late[-3:]


def test_camera_dropout_stops_forward_motion(request):
    seq, cmds = run_scenario(request, "camera_dropout", 5.0)
    assert [c for c in cmds if c[0] > 3.5] and all(c[1] <= 1e-6 for c in cmds if c[0] > 3.5)


def test_lidar_dropout_goes_no_lidar_and_zero(request):
    seq, cmds = run_scenario(request, "lidar_dropout", 4.5)
    assert seq[-1] == "NO_LIDAR" and all(abs(c[1]) + abs(c[2]) + abs(c[3]) == 0 for c in cmds if c[0] > 3.2)


def test_scenario_repeatability_same_state_sequence(request):
    a, _ = run_scenario(request, "person_lost_then_found", 6.0)
    b_, _ = run_scenario(request, "person_lost_then_found", 6.0)
    assert a == b_ and len(a) >= 2, (a, b_)


def test_rosbag_mcap_roundtrip_of_synthetic_fixture(request, tmp_path):
    from sensor_msgs.msg import LaserScan
    bag = tmp_path / "bag"
    b = Bench(); sp = ScenarioPlayer(b, "person_follow_straight")
    rec = subprocess.Popen(["ros2", "bag", "record", "-s", "mcap", "-o", str(bag), "/scan", "/person_detection"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2.5); sp.start(); time.sleep(3.0); sp.stop(); rec.send_signal(2); rec.wait(15)
    (bag / "PROVENANCE.json").write_text(json.dumps({"source": "synthetic", "scenario": "person_follow_straight", "physical_hardware": False}))
    info = subprocess.check_output(["ros2", "bag", "info", str(bag)], text=True)
    assert "mcap" in info and "/scan" in info and "/person_detection" in info
    b.record(LaserScan, "/scan")
    play = subprocess.Popen(["ros2", "bag", "play", str(bag)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert wait_for(lambda: len(b.msgs["/scan"]) >= 20, 20), "bag playback produced no scans"
    play.wait(20); b.close()
