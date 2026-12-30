"""Follower avoidance in a simulated rectangular aisle: it must never strafe into a side, nor move without a person."""
import math
import time
from types import SimpleNamespace

import pytest

from greenhouse_vision.lidar_sectors import ScanSectors
from greenhouse_vision.person_follower_fusion_node import PersonFollowerFusion

HALF_WIDTH = 0.20
DT = 0.05


def corridor_scan(left, right, front, back=6.0):
    """Scan of a box around the robot; the LiDAR is mounted 180 degrees reversed."""
    ranges = []
    for i in range(720):
        c, s = math.cos(i * math.pi / 360), math.sin(i * math.pi / 360)
        ranges.append(min(d for d in (
            front / c if c > 1e-9 else 99.0, back / -c if c < -1e-9 else 99.0,
            left / s if s > 1e-9 else 99.0, right / -s if s < -1e-9 else 99.0)))
    return SimpleNamespace(ranges=ranges, angle_min=-math.pi, angle_increment=math.pi / 360,
                           range_min=0.05, range_max=12.0)


class Robot:
    """The real decision code without ROS: only publishing and logging are replaced."""

    def __init__(self, left, right, front, person_seen_ago=None, visible=False):
        n = self.node = PersonFollowerFusion.__new__(PersonFollowerFusion)
        n.avoid_direction = 0
        n.avoid_trigger, n.avoid_release, n.side_trigger, n.emergency_stop = 0.80, 1.00, 0.30, 0.30
        n.avoid_strafe, n.avoid_max_angular = 0.20, 0.35
        n.search_timeout, n.search_angular, n.search_direction = 6.0, 0.45, 1.0
        n.scan_timeout, n.detection_timeout = 0.4, 0.5
        n.target_distance, n.distance_deadband = 1.5, 0.2
        n.kp_angular, n.max_angular, n.horizontal_deadband = 1.5, 0.8, 0.07
        n.kp_distance, n.min_linear, n.max_linear, n.forward_enable_error = 0.35, 0.2, 0.3, 0.28
        n.camera_hfov, n.target_sector, n.horizontal_error = math.radians(70), math.radians(6), 0.0
        n.person_detected = visible
        now = time.monotonic()
        n.last_person_seen_time = 0.0 if person_seen_ago is None else now - person_seen_ago
        n.last_detection_msg_time = now if visible else 0.0
        n.sectors, n.scan = ScanSectors(math.pi), object()
        n.publish_command = lambda x=0.0, y=0.0, z=0.0: setattr(self, "cmd", (x, y, z))
        n.publish_state = lambda state: setattr(self, "state", state)
        n.log = lambda *args: None
        n.distance_pub = SimpleNamespace(publish=lambda msg: None)
        self.visible, self.left, self.right, self.front = visible, left, right, front

    def step(self):
        n = self.node
        n.sectors.update(corridor_scan(self.left, self.right, self.front))
        n.last_scan_time = time.monotonic()
        if self.visible:
            n.last_detection_msg_time = n.last_person_seen_time = time.monotonic()
        n._control_loop()
        self.front -= self.cmd[0] * DT
        self.left -= self.cmd[1] * DT
        self.right += self.cmd[1] * DT


@pytest.mark.parametrize("left,right,front", [
    (1.0, 0.8, 0.6), (0.8, 1.0, 0.6),       # wall ahead, sides open
    (0.22, 0.34, 5.0), (0.34, 0.22, 5.0),   # narrow aisle, off centre
    (0.25, 0.25, 0.5),                      # boxed in
])
def test_never_strafes_into_a_side(left, right, front):
    robot = Robot(left, right, front, person_seen_ago=0.0, visible=True)
    start = min(left, right)
    for _ in range(200):
        robot.step()
        assert min(robot.left, robot.right) >= min(start, 0.28), (robot.state, robot.left, robot.right)
    assert robot.cmd[1] == 0.0


def test_held_stop_recovers_when_the_front_opens():
    robot = Robot(1.0, 0.8, 0.6, person_seen_ago=0.0, visible=True)
    for _ in range(200):
        robot.step()
    assert robot.state == "EMERGENCY_STOP"
    robot.front = 5.0
    for _ in range(40):
        robot.step()
    assert robot.state == "FOLLOW" and robot.cmd[0] > 0


@pytest.mark.parametrize("seen_ago,state", [(None, "NO_PERSON"), (60.0, "SEARCH_TIMEOUT")])
def test_no_person_means_no_motion_even_near_an_obstacle(seen_ago, state):
    robot = Robot(1.0, 0.8, 0.6, person_seen_ago=seen_ago)
    robot.step()
    assert robot.cmd == (0.0, 0.0, 0.0) and robot.state == state


def test_still_avoids_while_searching_but_ignores_the_old_bearing():
    robot = Robot(1.0, 0.8, 0.6, person_seen_ago=1.0)
    robot.node.person_detected, robot.node.horizontal_error = True, 0.5   # left over from a dead detector
    robot.step()
    assert robot.state == "AVOID_LEFT" and robot.cmd == (0.0, 0.20, 0.0)


@pytest.mark.parametrize("left,right,strafe", [(0.28, 0.29, 0.0), (0.28, 0.35, -0.20), (0.35, 0.28, 0.20)])
def test_search_escape_only_towards_free_space(left, right, strafe):
    robot = Robot(left, right, 5.0, person_seen_ago=1.0)
    robot.step()
    assert robot.cmd == (0.0, strafe, 0.0)
