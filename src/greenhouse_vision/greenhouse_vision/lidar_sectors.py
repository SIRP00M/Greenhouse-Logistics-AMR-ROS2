"""Vectorised LaserScan sector queries (same results as the original per-beam Python loops).

Original behaviour (person_follower_fusion_node, Phase 1 baseline), preserved here:
  * a beam is valid if finite and max(range_min, 0.10) <= r <= min(range_max, 8.0)
  * a beam belongs to a sector if |wrap(beam_angle - lidar_center)| <= half_width, where beam angles
    are accumulated as angle_min + k * increment by repeated addition and lidar_center is the robot
    angle plus the mounting offset
  * sector distance = median of the nearest (up to 5) valid ranges, or min(range_max, 8.0) if none

Fixed sectors are cached per scan geometry using the original scalar math, so they are bit-identical
to the old loops. The person (camera-bearing) sector changes every frame and is computed vectorised.
No beam is skipped or down-sampled.
"""

import math

import numpy as np

RANGE_FLOOR_M = 0.10
RANGE_CAP_M = 8.0


def _wrap_diff(a, b):
    return math.atan2(math.sin(a - b), math.cos(a - b))


def polar_bins(scan, lidar_offset_rad, count=180):
    """Nearest range in cm per bin of the robot frame (bin 0 = front, counting to the left); 0 = no return."""
    ranges = np.asarray(scan.ranges, dtype=np.float64)
    angles = scan.angle_min + scan.angle_increment * np.arange(len(ranges)) - lidar_offset_rad
    valid = (np.isfinite(ranges) & (ranges >= max(scan.range_min, RANGE_FLOOR_M))
             & (ranges <= min(scan.range_max, RANGE_CAP_M)))
    bins = np.rint(angles[valid] / (2 * math.pi / count)).astype(int) % count
    nearest = np.full(count, np.inf)
    np.minimum.at(nearest, bins, ranges[valid])
    return [int(round(r * 100)) if np.isfinite(r) else 0 for r in nearest]


class ScanSectors:
    def __init__(self, lidar_offset_rad):
        self.lidar_offset = float(lidar_offset_rad)
        self._geometry = None
        self._angles = None
        self._fixed_masks = {}
        self.ranges = None
        self.valid = None
        self.empty_distance = RANGE_CAP_M
        self.valid_count = 0

    # ------------------------------------------------------------------
    def update(self, scan):
        """Ingest a LaserScan. Returns False (and clears state) if the scan is unusable."""
        count = len(scan.ranges)
        increment = scan.angle_increment

        if (
            count == 0
            or not math.isfinite(scan.angle_min)
            or not math.isfinite(increment)
            or increment == 0.0
            or not math.isfinite(scan.range_max)
            or not math.isfinite(scan.range_min)
        ):
            self.ranges = None
            self.valid = None
            return False

        geometry = (count, scan.angle_min, increment)
        if geometry != self._geometry:
            self._geometry = geometry
            self._fixed_masks = {}
            steps = np.full(count, increment, dtype=np.float64)
            steps[0] = scan.angle_min
            # cumulative sum adds sequentially, matching `angle += increment` in the old loop
            self._angles = np.cumsum(steps)

        ranges = np.asarray(scan.ranges, dtype=np.float64)
        low = max(scan.range_min, RANGE_FLOOR_M)
        high = min(scan.range_max, RANGE_CAP_M)

        self.ranges = ranges
        self.valid = np.isfinite(ranges) & (ranges >= low) & (ranges <= high)
        self.valid_count = int(self.valid.sum())
        self.empty_distance = float(min(scan.range_max, RANGE_CAP_M))
        return True

    # ------------------------------------------------------------------
    def _lidar_center(self, robot_angle):
        return _wrap_diff(robot_angle + self.lidar_offset, 0.0)

    def _fixed_mask(self, robot_angle, half_width):
        key = (robot_angle, half_width)
        mask = self._fixed_masks.get(key)
        if mask is None:
            center = self._lidar_center(robot_angle)
            mask = np.fromiter(
                (abs(_wrap_diff(float(a), center)) <= half_width for a in self._angles),
                dtype=bool,
                count=len(self._angles),
            )
            if len(self._fixed_masks) < 64:  # bounded cache
                self._fixed_masks[key] = mask
        return mask

    def fixed_sector_values(self, robot_angle, half_width):
        """Valid ranges inside a fixed sector (cached, exact)."""
        if self.ranges is None:
            return np.empty(0)
        return self.ranges[self._fixed_mask(robot_angle, half_width) & self.valid]

    def dynamic_sector_values(self, robot_angle, half_width):
        """Valid ranges inside a sector that changes every call (vectorised, not cached)."""
        if self.ranges is None:
            return np.empty(0)
        center = self._lidar_center(robot_angle)
        delta = self._angles - center
        mask = np.abs(np.arctan2(np.sin(delta), np.cos(delta))) <= half_width
        return self.ranges[mask & self.valid]

    # ------------------------------------------------------------------
    @staticmethod
    def median_of_nearest(values, group_size):
        """Median of the `group_size` smallest values (original: sort, slice, statistics.median)."""
        count = min(group_size, len(values))
        if count == len(values):
            nearest = values
        else:
            nearest = np.partition(values, count - 1)[:count]
        return float(np.median(nearest))

    def sector_distance(self, robot_angle_deg, half_width_deg):
        values = self.fixed_sector_values(
            math.radians(robot_angle_deg), math.radians(half_width_deg)
        )
        if len(values) == 0:
            return self.empty_distance if self.ranges is not None else RANGE_CAP_M
        return self.median_of_nearest(values, 5)

    def person_distance(self, camera_angle_rad, half_width_rad):
        values = self.dynamic_sector_values(camera_angle_rad, half_width_rad)
        if len(values) < 2:
            return None
        return self.median_of_nearest(values, 7)
