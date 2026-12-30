"""Obstacle-avoidance sector math must equal the original per-beam loop (reference from fd5cad3)."""
import math
import random
from types import SimpleNamespace

import numpy as np
import pytest

from greenhouse_obstacle_avoidance.obstacle_avoidance_node import ObstacleAvoidanceNode


def reference(scan, offset_deg, half_deg):
    wrap = lambda a: (a + 180.0) % 360.0 - 180.0
    front, left, right, valid = [], [], [], 0
    for i, d in enumerate(scan.ranges):
        d = float(d)
        if not math.isfinite(d) or d < scan.range_min or d > scan.range_max:
            continue
        valid += 1
        rel = wrap(math.degrees(scan.angle_min + i * scan.angle_increment) - offset_deg)
        if abs(rel) <= half_deg: front.append(d)
        if 25.0 <= rel <= 85.0: left.append(d)
        if -85.0 <= rel <= -25.0: right.append(d)
    inf = math.inf
    return (min(front) if front else inf, min(left) if left else inf, min(right) if right else inf, valid)


class Harness:
    """Call the real unbound methods without creating a ROS node."""
    def __init__(self, offset, half):
        self.front_angle_offset_deg, self.front_half_angle_deg = offset, half
        self._geometry = None; self._relative_angles = None
    wrap_angle_degrees = staticmethod(ObstacleAvoidanceNode.wrap_angle_degrees)
    _relative_angles_for = ObstacleAvoidanceNode._relative_angles_for
    get_sector_distances = ObstacleAvoidanceNode.get_sector_distances


def rand_scan(rng, n):
    r = []
    for _ in range(n):
        x = rng.random()
        r.append(float("inf") if x < .05 else float("nan") if x < .08 else float(np.float32(rng.uniform(0.0, 14.0))))
    return SimpleNamespace(ranges=np.array(r, np.float32), angle_min=-math.pi, angle_increment=2 * math.pi / n, range_min=0.15, range_max=12.0)


@pytest.mark.parametrize("offset,half", [(0.0, 20.0), (180.0, 20.0), (-45.0, 30.0)])
@pytest.mark.parametrize("seed", range(5))
def test_matches_original(offset, half, seed):
    rng = random.Random(seed); scan = rand_scan(rng, rng.choice([360, 720]))
    h = Harness(offset, half)
    assert h.get_sector_distances(scan) == reference(scan, offset, half)


def test_regular_grid_edges_and_all_invalid():
    n = 720
    scan = SimpleNamespace(ranges=np.linspace(0.2, 9.0, n).astype(np.float32), angle_min=-math.pi, angle_increment=2 * math.pi / n, range_min=0.15, range_max=12.0)
    assert Harness(0.0, 20.0).get_sector_distances(scan) == reference(scan, 0.0, 20.0)
    bad = SimpleNamespace(ranges=np.full(n, np.inf, np.float32), angle_min=-math.pi, angle_increment=2 * math.pi / n, range_min=0.15, range_max=12.0)
    assert Harness(0.0, 20.0).get_sector_distances(bad) == (math.inf, math.inf, math.inf, 0)
