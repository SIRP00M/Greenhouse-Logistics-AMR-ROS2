"""serial_bridge + mecanum_odometry (original nodes) fed by Mock Pico + VirtualDrivetrain. SIMULATED kinematics only:
validates the software chain and sign/direction configuration, NOT torque, slip or real encoder accuracy."""
import math, time, pathlib, pytest
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from std_msgs.msg import String
from amr_testbench.drivetrain import DrivetrainConfig, VirtualDrivetrain
from amr_testbench.mock_pico import MockPico, MockConfig, Faults
from ros_helpers import Bench, Proc, wait_for, stop_all

LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)


def run_case(request, tw, secs, enc_dir=(1, 1, 1, 1), odom_dirs=(1, 1, 1, 1)):
    mock = MockPico(MockConfig(), Faults(), VirtualDrivetrain(DrivetrainConfig(encoder_dir=list(enc_dir))))
    path = mock.start(); b = Bench(); b.record(Odometry, "/odom"); b.record(String, "/control_mode"); pub = b.pub(Twist, "/cmd_vel")
    pr = [Proc(["ros2", "run", "pico_motor_bridge", "serial_bridge", "--ros-args", "-p", f"port:={path}"], LOGDIR / f"odb_{request.node.name}.log"),
          Proc(["ros2", "run", "robot_odometry", "mecanum_odometry", "--ros-args", "-p", "publish_tf:=false"] +
               sum([["-p", f"{w}_dir:={d}"] for w, d in zip(("fl", "fr", "rl", "rr"), odom_dirs)], []), LOGDIR / f"odo_{request.node.name}.log")]
    try:
        assert wait_for(lambda: b.last("/control_mode") is not None and b.last("/odom") is not None, 10)
        x0, y0, th0 = mock.dt.x, mock.dt.y, mock.dt.theta
        end = time.monotonic() + secs
        while time.monotonic() < end:
            pub.publish(tw); time.sleep(0.05)
        pub.publish(Twist()); time.sleep(1.5)                  # let it settle and the last ENC arrive
        o = b.last("/odom").pose.pose
        yaw = 2 * math.atan2(o.orientation.z, o.orientation.w)
        return (o.position.x, o.position.y, yaw), (mock.dt.x - x0, mock.dt.y - y0, mock.dt.theta - th0)
    finally:
        try:
            stop_all(*pr)
        finally:
            b.close(); mock.stop()


def tw(x=0.0, y=0.0, z=0.0):
    t = Twist(); t.linear.x, t.linear.y, t.angular.z = x, y, z; return t


@pytest.mark.parametrize("name,t", [("forward", tw(x=0.3)), ("lateral", tw(y=0.3)), ("rotate", tw(z=0.8))])
def test_odom_matches_virtual_drivetrain(request, name, t):
    odom, truth = run_case(request, t, 2.0)
    assert math.hypot(truth[0], truth[1]) > 0.1 or abs(truth[2]) > 0.3, truth
    assert odom[0] == pytest.approx(truth[0], abs=0.03 + 0.05 * abs(truth[0]))
    assert odom[1] == pytest.approx(truth[1], abs=0.03 + 0.05 * abs(truth[1]))
    assert odom[2] == pytest.approx(truth[2], abs=0.05 + 0.05 * abs(truth[2]))


def test_encoder_direction_mismatch_is_detected_and_fixable_by_odom_param(request):
    flipped = (1, -1, 1, -1)                                   # emulate two reversed encoders
    bad, truth = run_case(request, tw(x=0.3), 2.0, enc_dir=flipped)
    assert abs(bad[0] - truth[0]) > 0.2, "mismatch must be visible in odometry"
    good, truth = run_case(request, tw(x=0.3), 2.0, enc_dir=flipped, odom_dirs=flipped)
    assert good[0] == pytest.approx(truth[0], abs=0.03 + 0.05 * abs(truth[0]))


def test_encoder_counter_jump_does_not_teleport_pose():
    """Pico reboot / ENC_RESET / lost messages produce a huge tick delta: odometry must re-baseline, not integrate it.

    Positive control first (valid ticks DO move the pose, so a frozen node cannot pass), then the jump (pose must not
    move, a fresh /odom must follow, and the node must log it), then valid ticks again (it recovered, not stuck).
    """
    from std_msgs.msg import Int64MultiArray
    STEP, N = 100, 20                                         # 100 ticks/msg is far below max_delta_ticks (5000)
    JUMP = 200_000_000
    b = Bench(); b.record(Odometry, "/odom"); ticks = b.pub(Int64MultiArray, "/wheel_encoder_ticks")
    p = None
    try:
        p = Proc(["ros2", "run", "robot_odometry", "mecanum_odometry", "--ros-args", "-p", "publish_tf:=false"], LOGDIR / "odo_jump.log")
        def send(base, step=0, n=15):
            for i in range(n):
                m = Int64MultiArray(); m.data = [base + step * i] * 4; ticks.publish(m); time.sleep(0.05)
            return base + step * (n - 1)
        def pos():
            o = b.last("/odom").pose.pose.position; return o.x, o.y
        # readiness barrier: the odometry node must be subscribed before the first tick is sent (else ticks are silently lost)
        assert b.wait_subscribers(ticks, 20), "odometry node never subscribed to /wheel_encoder_ticks"
        t0 = time.monotonic()
        last = send(0)
        assert b.wait_new("/odom", t0, 1, 8), "no /odom after baseline ticks"
        # positive control: valid forward motion must be integrated
        t1 = time.monotonic(); last = send(last + STEP, STEP, N)
        assert b.wait_new("/odom", t1, 1, 5), "no fresh /odom after valid motion"
        x_ctrl, y_ctrl = pos()
        assert x_ctrl > 0.1, f"positive control failed: valid ticks produced x={x_ctrl:.3f} (odometry not integrating)"
        # stimulus: absurd jump (e.g. counter garbage), then the counter keeps reporting the new value
        t2 = time.monotonic(); last = send(JUMP, 0, 15)
        assert b.wait_new("/odom", t2, 1, 5), "no fresh /odom after the jump stimulus"   # post-stimulus sample, not a stale one
        assert "Encoder jump" in (LOGDIR / "odo_jump.log").read_text(errors="replace"), "node never saw the jump (stimulus lost)"
        x_j, y_j = pos()
        assert abs(x_j - x_ctrl) < 0.02 and abs(y_j - y_ctrl) < 0.02, f"pose moved on a counter jump: ({x_ctrl:.3f},{y_ctrl:.3f}) -> ({x_j:.3f},{y_j:.3f})"
        # recovery: valid ticks after the re-baseline are integrated again
        t3 = time.monotonic(); send(last + STEP, STEP, N)
        assert b.wait_new("/odom", t3, 1, 5), "no fresh /odom after recovery ticks"
        assert pos()[0] > x_j + 0.1, "odometry did not resume integrating after the re-baseline"
    finally:
        try:
            if p is not None: stop_all(p)
        finally:
            b.close()
