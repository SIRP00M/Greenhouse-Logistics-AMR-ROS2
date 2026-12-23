import signal
"""Original follower / obstacle-avoidance nodes driven by synthetic LiDAR + person fixtures. SIMULATED.
Asserts safety invariants and sign conventions, not tuned performance."""
import time, pathlib, pytest
from geometry_msgs.msg import Twist
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from greenhouse_vision_msgs.msg import PersonDetection
from amr_testbench.synthetic import make_scan, make_person, person_bearing_deg
from ros_helpers import Bench, Proc, wait_for, stop_all

LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)


class Feeder:
    """Publishes scan/person at fixed rate from mutable fields; None => stop publishing that stream."""
    def __init__(self, b, hz=20):
        self.b, self.scan, self.person, self.hz = b, None, None, hz
        self.ps, self.pp = b.pub(LaserScan, "/scan"), b.pub(PersonDetection, "/person_detection")
        import threading
        self._run = True
        self.th = threading.Thread(target=self._loop, daemon=True); self.th.start()

    def _loop(self):
        while self._run:
            if self.scan is not None: self.ps.publish(self.scan)
            if self.person is not None: self.pp.publish(self.person)
            time.sleep(1 / self.hz)

    def stop(self): self._run = False; self.th.join(2)


def _teardown(b, f, p):
    """Stop everything that was started (any of f/p may be None if setup failed early); leaked process group fails the test."""
    try:
        if f is not None: f.stop()
    finally:
        try:
            if p is not None: stop_all(p)
        finally:
            b.close()


def stop_and_expect_zero(b, p, sig):
    """Robot must be commanding motion BEFORE the signal; a NEW zero Twist must be received AFTER it. Returns the exit code."""
    cmds, _ = window(b, 1.0)
    assert any(c.linear.x != 0 or c.linear.y != 0 or c.angular.z != 0 for c in cmds), "precondition: nonzero command before the signal"
    assert time.monotonic() - b.msgs["/cmd_vel"][-1][0] < 0.5, "precondition: command stream must be live at signal time"
    t_sig = time.monotonic()
    rc = p.interrupt(sig=sig)
    zero = lambda m: m.linear.x == 0 and m.linear.y == 0 and m.angular.z == 0
    assert wait_for(lambda: any(zero(m) for m in b.since("/cmd_vel", t_sig)), 3), "no NEW zero Twist received after the signal"
    after = b.since("/cmd_vel", t_sig)
    assert zero(after[-1]), "last command after the signal is not zero"
    assert not p.forced, "node had to be SIGKILLed (shutdown hung)"
    return rc


@pytest.fixture
def fusion(request):
    b = Bench(); b.record(Twist, "/cmd_vel"); b.record(String, "/follow_state")
    f = p = None
    try:
        f = Feeder(b)
        p = Proc(["ros2", "run", "greenhouse_vision", "person_follower_fusion"], LOGDIR / f"fusion_{request.node.name}.log")
        # readiness barrier (replaces sleep(2.0)): node subscribed to both inputs AND has produced its first state + command
        assert wait_for(lambda: f.ps.get_subscription_count() >= 1 and f.pp.get_subscription_count() >= 1
                        and b.last("/follow_state") is not None and b.last("/cmd_vel") is not None, 30), "fusion node never became ready"
        yield b, f, p
    finally:                                              # runs even if the readiness assertion above failed
        _teardown(b, f, p)


def window(b, secs=1.0):
    t0 = time.monotonic(); time.sleep(secs)
    cmds, states = b.since("/cmd_vel", t0), [s.data for s in b.since("/follow_state", t0)]
    assert cmds, "no /cmd_vel received in window (vacuous assertions below would pass)"
    if "/follow_state" in b.msgs: assert states, "no /follow_state received in window"
    return cmds, states


def test_no_inputs_is_stationary_and_reports_no_lidar(fusion):
    b, f, p = fusion
    cmds, states = window(b)
    assert states and set(states) == {"NO_LIDAR"}
    assert all(c.linear.x == 0 and c.linear.y == 0 and c.angular.z == 0 for c in cmds)


def test_follow_centered_person_moves_forward_within_limits(fusion):
    b, f, p = fusion
    f.scan = make_scan([(0.0, 6.0, 3.0)]); f.person = make_person(horizontal_error=0.0)
    cmds, states = window(b, 1.5)
    assert "FOLLOW" in states, states
    fwd = [c.linear.x for c in cmds[-10:]]
    assert all(0 < x <= 0.3 + 1e-6 for x in fwd), fwd


@pytest.mark.parametrize("err", [0.5, -0.5])
def test_turns_toward_person_sign_convention(fusion, err):
    b, f, p = fusion
    f.scan = make_scan([(person_bearing_deg(err), 6.0, 3.0)]); f.person = make_person(horizontal_error=err)
    cmds, states = window(b, 1.5)
    z = [c.angular.z for c in cmds[-10:]]
    assert all((v < 0) == (err > 0) and v != 0 for v in z), (err, z, set(states))   # +err = person right => negative (clockwise) yaw


def test_too_close_person_never_commanded_forward(fusion):
    b, f, p = fusion
    f.scan = make_scan([(0.0, 6.0, 0.9)]); f.person = make_person()
    cmds, states = window(b, 1.2)
    assert all(c.linear.x <= 1e-6 for c in cmds[-10:]), [c.linear.x for c in cmds[-10:]]


def test_emergency_obstacle_blocks_forward_motion(fusion):
    b, f, p = fusion
    f.scan = make_scan([(0.0, 25.0, 0.25)]); f.person = make_person()
    cmds, states = window(b, 1.2)
    assert "EMERGENCY_STOP" in states or all(c.linear.x <= 1e-6 for c in cmds[-10:]), set(states)
    assert all(c.linear.x <= 1e-6 for c in cmds[-10:])


def test_stale_person_data_stops_forward_motion(fusion):
    b, f, p = fusion
    f.scan = make_scan([(0.0, 6.0, 3.0)]); f.person = make_person()
    window(b, 1.0); f.person = None                       # camera data goes missing
    time.sleep(1.2)
    cmds, states = window(b, 1.0)
    assert all(c.linear.x <= 1e-6 for c in cmds), [c.linear.x for c in cmds]
    assert "FOLLOW" not in states


def test_person_lost_detected_false_no_forward_motion(fusion):
    b, f, p = fusion
    f.scan = make_scan([(0.0, 6.0, 3.0)]); f.person = make_person(detected=False)
    cmds, states = window(b, 1.2)
    assert all(c.linear.x <= 1e-6 for c in cmds)


def test_missing_lidar_stops_robot_within_timeout(fusion):
    b, f, p = fusion
    f.scan = make_scan([(0.0, 6.0, 3.0)]); f.person = make_person()
    window(b, 1.0); f.scan = None
    time.sleep(0.9)                                       # scan_timeout=0.4 s
    cmds, states = window(b, 1.0)
    assert set(states) == {"NO_LIDAR"} and all(c.linear.x == 0 and c.angular.z == 0 and c.linear.y == 0 for c in cmds)


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM], ids=["SIGINT", "SIGTERM"])
def test_shutdown_publishes_zero_command(fusion, sig):
    """K4 regression (fixed): a final zero Twist is PUBLISHED and RECEIVED before the process exits.

    The robot is actively following (non-zero command) when the signal arrives, so a zero command at
    the end can only come from the shutdown path, not from an idle node.
    """
    b, f, p = fusion
    f.scan = make_scan([(0.0, 6.0, 3.0)]); f.person = make_person()
    window(b, 1.0)
    rc = stop_and_expect_zero(b, p, sig)
    last = b.last("/cmd_vel")
    # SIGTERM also kills the `ros2 run` wrapper (rc -15); the evidence is the received zero Twist + no hang
    assert rc in (0, -signal.SIGTERM) and (sig == signal.SIGTERM or rc == 0), f"unclean exit code {rc}"
    assert last.linear.x == 0 and last.angular.z == 0 and last.linear.y == 0


@pytest.fixture
def avoid(request):
    b = Bench(); b.record(Twist, "/cmd_vel")
    f = p = None
    try:
        f = Feeder(b)
        p = Proc(["ros2", "run", "greenhouse_obstacle_avoidance", "obstacle_avoidance"], LOGDIR / f"avoid_{request.node.name}.log")
        # readiness barrier (replaces sleep(1.5)): node subscribed to /scan and publishing /cmd_vel
        assert wait_for(lambda: f.ps.get_subscription_count() >= 1 and b.last("/cmd_vel") is not None, 30), "avoidance node never became ready"
        yield b, f, p
    finally:
        _teardown(b, f, p)


def test_avoidance_clear_path_goes_forward_blocked_path_stops(avoid):
    b, f, p = avoid
    f.scan = make_scan([], lidar_offset_deg=0.0, background=6.0)
    cmds, _ = window(b, 1.0)
    assert cmds and all(0 < c.linear.x <= 0.12 + 1e-6 for c in cmds[-5:])
    f.scan = make_scan([(0.0, 20.0, 0.25)], lidar_offset_deg=0.0, background=6.0)
    time.sleep(0.5); cmds, _ = window(b, 1.0)
    assert all(c.linear.x <= 1e-6 for c in cmds)


def test_avoidance_stale_scan_stops(avoid):
    b, f, p = avoid
    f.scan = make_scan([], lidar_offset_deg=0.0, background=6.0); window(b, 1.0); f.scan = None
    time.sleep(1.0); cmds, _ = window(b, 1.0)
    assert all(c.linear.x == 0 and c.linear.y == 0 and c.angular.z == 0 for c in cmds), [(c.linear.x, c.angular.z) for c in cmds[-3:]]


def test_avoidance_all_no_return_scan_is_treated_as_unsafe_and_stops(avoid):
    """Observed: scan with < minimum_valid_points valid ranges => robot stops (fails safe)."""
    b, f, p = avoid
    f.scan = make_scan([], lidar_offset_deg=0.0)
    cmds, _ = window(b, 1.0)
    assert all(c.linear.x == 0 for c in cmds)


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM], ids=["SIGINT", "SIGTERM"])
def test_avoidance_shutdown_publishes_zero_command(avoid, sig):
    b, f, p = avoid
    f.scan = make_scan([], lidar_offset_deg=0.0, background=6.0)
    window(b, 1.0)
    rc = stop_and_expect_zero(b, p, sig)
    last = b.last("/cmd_vel")
    assert rc in (0, -signal.SIGTERM)  # None would mean it hung and was SIGKILLed
    assert last.linear.x == 0 and last.linear.y == 0 and last.angular.z == 0
