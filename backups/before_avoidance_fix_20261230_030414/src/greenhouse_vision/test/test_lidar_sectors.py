"""ScanSectors must give the same answers as the original per-beam loops (reference copied from fd5cad3)."""
import math
import random
import statistics
from types import SimpleNamespace

import numpy as np
import pytest

from greenhouse_vision.lidar_sectors import ScanSectors


# ---- reference: original implementation (legacy fd5cad3, person_follower_fusion_node.py) ----
class Reference:
    def __init__(self, offset_deg, scan):
        self.lidar_offset = math.radians(offset_deg)
        self.scan = scan

    @staticmethod
    def angle_difference(a, b):
        return math.atan2(math.sin(a - b), math.cos(a - b))

    def valid_range(self, value):
        if not math.isfinite(value):
            return False
        return max(self.scan.range_min, 0.10) <= value <= min(self.scan.range_max, 8.0)

    def robot_to_lidar_angle(self, robot_angle):
        angle = robot_angle + self.lidar_offset
        return math.atan2(math.sin(angle), math.cos(angle))

    def ranges_in_robot_sector(self, robot_angle, half_width):
        center = self.robot_to_lidar_angle(robot_angle)
        values = []
        angle = self.scan.angle_min
        for distance in self.scan.ranges:
            if abs(self.angle_difference(angle, center)) <= half_width and self.valid_range(distance):
                values.append(float(distance))
            angle += self.scan.angle_increment
        return values

    def sector_distance(self, deg, half_deg):
        values = self.ranges_in_robot_sector(math.radians(deg), math.radians(half_deg))
        if not values:
            return min(float(self.scan.range_max), 8.0)
        values.sort()
        return float(statistics.median(values[:min(5, len(values))]))

    def person_distance(self, camera_angle, half_width):
        values = self.ranges_in_robot_sector(camera_angle, half_width)
        if len(values) < 2:
            return None
        values.sort()
        return float(statistics.median(values[:min(7, len(values))]))


def make_scan(rng, n=720, range_min=0.15, range_max=12.0):
    ranges = []
    for _ in range(n):
        r = rng.random()
        if r < 0.05:
            ranges.append(float("inf"))
        elif r < 0.08:
            ranges.append(float("nan"))
        elif r < 0.10:
            ranges.append(0.0)
        else:
            ranges.append(float(np.float32(rng.uniform(0.05, 14.0))))  # float32 like LaserScan
    return SimpleNamespace(ranges=np.array(ranges, dtype=np.float32), angle_min=-math.pi,
                           angle_increment=2 * math.pi / n, range_min=range_min, range_max=range_max)


FIXED = [(0.0, 18.0), (40.0, 18.0), (-40.0, 18.0), (90.0, 22.0), (-90.0, 22.0)]


@pytest.mark.parametrize("offset", [0.0, 180.0, 90.0, -37.5])
@pytest.mark.parametrize("seed", range(6))
def test_fixed_sectors_identical_to_original(offset, seed):
    rng = random.Random(seed)
    scan = make_scan(rng, n=rng.choice([360, 720, 1080]))
    ref = Reference(offset, scan)
    new = ScanSectors(math.radians(offset))
    assert new.update(scan)
    for deg, half in FIXED:
        assert new.sector_distance(deg, half) == ref.sector_distance(deg, half), (deg, half)


@pytest.mark.parametrize("seed", range(6))
def test_person_sector_identical_to_original(seed):
    rng = random.Random(100 + seed)
    scan = make_scan(rng)
    ref = Reference(180.0, scan)
    new = ScanSectors(math.radians(180.0))
    assert new.update(scan)
    half = math.radians(6.0)
    for _ in range(40):
        bearing = math.radians(rng.uniform(-35, 35))
        assert new.person_distance(bearing, half) == ref.person_distance(bearing, half)


def test_regular_grid_boundaries_match_original():
    """Synthetic scans sit exactly on the sector edges (worst case for float ties)."""
    n = 720
    scan = SimpleNamespace(ranges=np.linspace(0.3, 7.5, n).astype(np.float32), angle_min=-math.pi,
                           angle_increment=2 * math.pi / n, range_min=0.15, range_max=12.0)
    ref, new = Reference(180.0, scan), ScanSectors(math.radians(180.0))
    new.update(scan)
    for deg, half in FIXED:
        assert new.sector_distance(deg, half) == ref.sector_distance(deg, half)
    for deg in range(-30, 31, 5):
        b = math.radians(deg)
        assert new.person_distance(b, math.radians(6.0)) == ref.person_distance(b, math.radians(6.0))


@pytest.mark.parametrize("bad", [
    SimpleNamespace(ranges=[], angle_min=0.0, angle_increment=0.01, range_min=0.1, range_max=10.0),
    SimpleNamespace(ranges=[1.0] * 10, angle_min=0.0, angle_increment=0.0, range_min=0.1, range_max=10.0),
    SimpleNamespace(ranges=[1.0] * 10, angle_min=float("nan"), angle_increment=0.1, range_min=0.1, range_max=10.0),
    SimpleNamespace(ranges=[1.0] * 10, angle_min=0.0, angle_increment=0.1, range_min=0.1, range_max=float("inf")),
])
def test_invalid_scan_geometry_rejected(bad):
    assert ScanSectors(0.0).update(bad) is False


def test_geometry_change_invalidates_cache_and_cache_is_bounded():
    s = ScanSectors(0.0)
    a = SimpleNamespace(ranges=np.full(100, 2.0, np.float32), angle_min=-math.pi, angle_increment=2 * math.pi / 100, range_min=0.1, range_max=10.0)
    assert s.update(a) and s.sector_distance(0, 10) == 2.0
    b = SimpleNamespace(ranges=np.full(50, 3.0, np.float32), angle_min=-math.pi, angle_increment=2 * math.pi / 50, range_min=0.1, range_max=10.0)
    assert s.update(b) and s.sector_distance(0, 10) == 3.0
    for i in range(200):
        s.sector_distance(i * 0.01, 10)
    assert len(s._fixed_masks) <= 64


def test_nan_inf_and_out_of_range_are_never_used():
    r = np.array([float("nan"), float("inf"), -1.0, 0.05, 0.09, 9.0, 0.5, 0.6], np.float32)
    scan = SimpleNamespace(ranges=r, angle_min=-math.pi, angle_increment=2 * math.pi / 8, range_min=0.15, range_max=12.0)
    s = ScanSectors(0.0); s.update(scan)
    assert s.valid_count == 2  # 0.5 and 0.6 only (9.0 > cap 8.0, <0.10 floor, nan/inf rejected)
