"""serial_bridge + mecanum_odometry (original nodes) fed by Mock Pico + VirtualDrivetrain. SIMULATED kinematics only:
validates the software chain and sign/direction configuration, NOT torque, slip or real encoder accuracy."""
import math, time, pathlib, pytest
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from std_msgs.msg import String
from amr_testbench.drivetrain import DrivetrainConfig, VirtualDrivetrain
from amr_testbench.mock_pico import MockPico, MockConfig, Faults
from ros_helpers import Bench, Proc, wait_for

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
        for p in pr: p.interrupt()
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
    """Pico reboot / ENC_RESET / lost messages produce a huge tick delta: odometry must re-baseline, not integrate it."""
    from std_msgs.msg import Int64MultiArray
    b = Bench(); b.record(Odometry, "/odom"); ticks = b.pub(Int64MultiArray, "/wheel_encoder_ticks")
    p = Proc(["ros2", "run", "robot_odometry", "mecanum_odometry", "--ros-args", "-p", "publish_tf:=false"], LOGDIR / "odo_jump.log")
    try:
        def send(v, n=15):
            for _ in range(n):
                m = Int64MultiArray(); m.data = list(v); ticks.publish(m); time.sleep(0.05)
        send([0, 0, 0, 0])
        assert wait_for(lambda: b.last("/odom") is not None, 8)
        send([200_000_000] * 4, 3)                       # absurd jump (e.g. counter garbage)
        send([200_000_000] * 4)
        o = b.last("/odom").pose.pose
        assert abs(o.position.x) < 0.5 and abs(o.position.y) < 0.5, f"pose teleported to {o.position.x:.1f},{o.position.y:.1f}"
    finally:
        p.interrupt(); b.close()
