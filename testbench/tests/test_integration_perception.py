import signal
"""Original follower / obstacle-avoidance nodes driven by synthetic LiDAR + person fixtures. SIMULATED.
Asserts safety invariants and sign conventions, not tuned performance."""
import time, pathlib, pytest
from geometry_msgs.msg import Twist
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from greenhouse_vision_msgs.msg import PersonDetection
from amr_testbench.synthetic import make_scan, make_person, person_bearing_deg
from ros_helpers import Bench, Proc, wait_for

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

    def stop(self): self._run = False


@pytest.fixture
def fusion(request):
    b = Bench(); b.record(Twist, "/cmd_vel"); b.record(String, "/follow_state")
    f = Feeder(b)
    p = Proc(["ros2", "run", "greenhouse_vision", "person_follower_fusion"], LOGDIR / f"fusion_{request.node.name}.log")
    time.sleep(2.0)
    yield b, f, p
    f.stop(); p.interrupt(); b.close()


def window(b, secs=1.0):
    t0 = time.monotonic(); time.sleep(secs)
    return b.since("/cmd_vel", t0), [s.data for s in b.since("/follow_state", t0)]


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
    moving = b.last("/cmd_vel")
    assert moving.linear.x > 0, "precondition: robot must be commanding motion before the signal"
    rc = p.interrupt(sig=sig); time.sleep(0.3)
    last = b.last("/cmd_vel")
    # SIGTERM also kills the `ros2 run` wrapper (rc -15); the evidence is the received zero Twist + no hang
    assert rc in (0, -signal.SIGTERM) and (sig == signal.SIGTERM or rc == 0), f"unclean exit code {rc}"
    assert last.linear.x == 0 and last.angular.z == 0 and last.linear.y == 0


@pytest.fixture
def avoid(request):
    b = Bench(); b.record(Twist, "/cmd_vel"); f = Feeder(b)
    p = Proc(["ros2", "run", "greenhouse_obstacle_avoidance", "obstacle_avoidance"], LOGDIR / f"avoid_{request.node.name}.log")
    time.sleep(1.5)
    yield b, f, p
    f.stop(); p.interrupt(); b.close()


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
    assert b.last("/cmd_vel").linear.x > 0
    rc = p.interrupt(sig=sig); time.sleep(0.3)
    last = b.last("/cmd_vel")
    assert rc in (0, -signal.SIGTERM)  # None would mean it hung and was SIGKILLed
    assert last.linear.x == 0 and last.linear.y == 0 and last.angular.z == 0
