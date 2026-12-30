"""mapping.launch.py handheld:=true on synthetic scans of a room. SIMULATED: perfect ranges, no noise.

The LiDAR walks 1 m forward with no odometry at all, so the pose can only come from scan matching (and only
in the right direction if the laser transform matches the follower's 180 degree mounting convention).
"""
import math
import pathlib
import time

from nav_msgs.msg import OccupancyGrid
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformListener

from ros_helpers import Bench, Proc, stop_all, wait_for

LOGDIR = pathlib.Path("/tmp/amr_testbench_logs"); LOGDIR.mkdir(exist_ok=True)
# walls of an uneven room and a box in it, metres, start pose at (0, 0) facing +x
WALLS = [((-2, -1.5), (4, -1.5)), ((4, -1.5), (4, 2)), ((4, 2), (-2, 2)), ((-2, 2), (-2, -1.5)),
         ((2, 0.8), (2.6, 0.8)), ((2.6, 0.8), (2.6, 1.4)), ((2.6, 1.4), (2, 1.4)), ((2, 1.4), (2, 0.8))]
BEAMS = 360


def cast(x, angle):
    """Distance from (x, 0) to the nearest wall in that direction."""
    dx, dy, best = math.cos(angle), math.sin(angle), 12.0
    for (ax, ay), (bx, by) in WALLS:
        ex, ey = bx - ax, by - ay
        cross = dx * ey - dy * ex
        if abs(cross) < 1e-9:
            continue
        r = ((ax - x) * ey - ay * ex) / cross
        s = ((ax - x) * dy - ay * dx) / cross
        if 0 < r < best and 0 <= s <= 1:
            best = r
    return best


def test_handheld_mapping_builds_the_room_and_follows_the_lidar():
    launch = Proc(["ros2", "launch", "greenhouse_vision", "mapping.launch.py", "handheld:=true"],
                  LOGDIR / "mapping.log")
    bench = Bench()
    try:
        bench.record(OccupancyGrid, "/map", QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        tf = Buffer()
        TransformListener(tf, bench.node)
        scans = bench.pub(LaserScan, "/scan")
        assert bench.wait_subscribers(scans, 30), "slam_toolbox never subscribed to /scan"

        def publish(x):
            scan = LaserScan()
            scan.header.stamp = bench.node.get_clock().now().to_msg()
            scan.header.frame_id = "laser"
            scan.angle_min, scan.angle_increment = -math.pi, 2 * math.pi / BEAMS
            scan.angle_max = scan.angle_min + scan.angle_increment * (BEAMS - 1)
            scan.range_min, scan.range_max = 0.05, 12.0
            # mounted reversed: robot angle = scan angle - 180 degrees
            scan.ranges = [float(cast(x, scan.angle_min + i * scan.angle_increment - math.pi)) for i in range(BEAMS)]
            scans.publish(scan)
            time.sleep(0.25)

        for step in range(20):
            publish(0.0)
        for step in range(1, 21):
            publish(step * 0.05)
        for step in range(20):
            publish(1.0)

        assert wait_for(lambda: bench.last("/map") is not None, 10), "no /map"
        grid = bench.last("/map")
        walls = sum(1 for v in grid.data if v >= 65)
        assert walls > 200, f"only {walls} occupied cells"
        assert grid.info.width * grid.info.resolution >= 5.5 and grid.info.height * grid.info.resolution >= 3.0
        pose = tf.lookup_transform("map", "base_link", Time()).transform.translation
        assert abs(pose.x - 1.0) < 0.2 and abs(pose.y) < 0.2, f"pose ({pose.x:.2f}, {pose.y:.2f}), expected (1, 0)"
    finally:
        try:
            stop_all(launch)
        finally:
            bench.close()
