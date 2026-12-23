"""Repeatable scenario playback into the original fusion follower + rosbag2 (mcap) record/replay. SIMULATED."""
import json, pathlib, subprocess, time, shutil, pytest
from geometry_msgs.msg import Twist
from std_msgs.msg import String
from amr_testbench.scenarios import ScenarioPlayer, SCENARIOS
from ros_helpers import Bench, Proc, wait_for, stop_all

LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)


def run_scenario(request, name, secs):
    b = Bench(); b.record(Twist, "/cmd_vel"); b.record(String, "/follow_state")
    sp = p = None
    try:
        sp = ScenarioPlayer(b, name)          # publishers exist before the node starts so discovery can be awaited
        p = Proc(["ros2", "run", "greenhouse_vision", "person_follower_fusion"], LOGDIR / f"scn_{name}.log")
        # readiness barrier (replaces sleep(2.0))
        assert wait_for(lambda: sp.ps.get_subscription_count() >= 1 and sp.pp.get_subscription_count() >= 1
                        and b.last("/follow_state") is not None and b.last("/cmd_vel") is not None, 30), "fusion node never became ready"
        sp.start(); t0 = time.monotonic(); time.sleep(secs); sp.stop()
        seq = []
        for _, m in b.msgs["/follow_state"]:
            if not seq or seq[-1] != m.data: seq.append(m.data)
        cmds = [(round(t - t0, 2), c.linear.x, c.linear.y, c.angular.z) for t, c in b.msgs["/cmd_vel"]]
    finally:
        try:
            if sp is not None and sp.t0 is not None: sp.stop()      # idempotent; covers an early assertion/exception
        finally:
            try:
                if p is not None: stop_all(p)
            finally:
                b.close()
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


def _reap(proc, timeout=5):
    """Make sure a helper subprocess is gone; returns its exit code (None if it had to be SIGKILLed)."""
    if proc is None:
        return 0
    if proc.poll() is None:
        proc.send_signal(2)
        try:
            return proc.wait(timeout)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait()
            return None
    return proc.returncode


def test_rosbag_mcap_roundtrip_of_synthetic_fixture(request, tmp_path):
    from sensor_msgs.msg import LaserScan
    from rosbag2_interfaces.srv import Resume
    bag = tmp_path / "bag"
    b = Bench(); sp = ScenarioPlayer(b, "person_follow_straight")
    rec = play = None
    try:
        rec = subprocess.Popen(["ros2", "bag", "record", "-s", "mcap", "-o", str(bag), "/scan", "/person_detection"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # recorder readiness (replaces sleep(2.5)): recorder is subscribed to both topics
        assert wait_for(lambda: sp.ps.get_subscription_count() >= 1 and sp.pp.get_subscription_count() >= 1, 30), "recorder never subscribed"
        sp.start(); time.sleep(3.0); sp.stop()
        rc = _reap(rec); rec = None
        assert rc == 0, f"ros2 bag record did not exit cleanly after SIGINT (rc={rc})"
        (bag / "PROVENANCE.json").write_text(json.dumps({"source": "synthetic", "scenario": "person_follow_straight", "physical_hardware": False}))
        info = subprocess.check_output(["ros2", "bag", "info", str(bag)], text=True)
        assert "mcap" in info and "/scan" in info and "/person_detection" in info
        b.record(LaserScan, "/scan")
        # player readiness: start paused, wait until our subscriber sees the player's publisher (ours + player = 2), then resume
        play = subprocess.Popen(["ros2", "bag", "play", "--start-paused", str(bag)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cli = b.node.create_client(Resume, "/rosbag2_player/resume")
        assert wait_for(lambda: b.node.count_publishers("/scan") >= 2 and cli.service_is_ready(), 30), "bag player never became ready"
        assert cli.call(Resume.Request(), timeout_sec=10) is not None, "resume failed"
        assert wait_for(lambda: len(b.msgs["/scan"]) >= 20, 20), "bag playback produced no scans"
        assert play.wait(20) == 0, f"ros2 bag play exited with {play.returncode}"
        play = None
    finally:
        try:
            if sp.t0 is not None: sp.stop()
            _reap(rec); _reap(play)
        finally:
            b.close()
