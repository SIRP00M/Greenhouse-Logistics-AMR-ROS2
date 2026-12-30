import math
from types import SimpleNamespace

from greenhouse_vision.lidar_sectors import polar_bins


def test_bins_are_in_the_robot_frame_with_the_reversed_lidar():
    scan = SimpleNamespace(ranges=[1.0, 2.0, 3.0, float("inf"), 0.05], angle_min=math.pi,
                           angle_increment=math.pi / 2, range_min=0.05, range_max=16.0)
    bins = polar_bins(scan, math.pi, count=4)  # offset 180: the raw rear beam is the robot's front
    assert bins == [100, 200, 300, 0]          # front, left, rear; no return / too close are dropped
