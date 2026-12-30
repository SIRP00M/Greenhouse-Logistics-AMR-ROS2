"""Synthetic perception fixtures (SIMULATED). Pure-python builders; ROS msgs imported lazily.

Provenance: every fixture is generated from code, not recorded from the robot or a greenhouse.
Geometry follows the production fusion follower: robot angle +left, front 0 deg; lidar angle = robot angle + lidar_offset
(production launch default 180 deg, 'LiDAR mounted front/back reversed'); camera bearing = -horizontal_error * hfov/2.
"""
import math

FIXTURE_PROVENANCE = {"source": "synthetic", "generator": "amr_testbench.synthetic", "physical_hardware": False}


def make_scan(obstacles=(), lidar_offset_deg=180.0, n=720, range_min=0.15, range_max=12.0, stamp=None, frame_id="laser", background=None):
    """background: constant wall range in metres (None => +inf no-return). obstacles: iterable of (robot_angle_deg, half_width_deg, distance_m). Empty space reads +inf (as RPLIDAR no-return)."""
    from sensor_msgs.msg import LaserScan
    msg = LaserScan()
    if stamp is not None:
        msg.header.stamp = stamp
    msg.header.frame_id = frame_id
    msg.angle_min = -math.pi
    msg.angle_max = math.pi
    msg.angle_increment = 2 * math.pi / n
    msg.range_min = range_min
    msg.range_max = range_max
    ranges = []
    for i in range(n):
        lidar_a = msg.angle_min + i * msg.angle_increment
        robot_a = math.degrees(math.atan2(math.sin(lidar_a - math.radians(lidar_offset_deg)),
                                          math.cos(lidar_a - math.radians(lidar_offset_deg))))
        r = float("inf") if background is None else float(background)
        for ang, hw, dist in obstacles:
            d = (robot_a - ang + 180) % 360 - 180
            if abs(d) <= hw:
                r = min(r, dist)
        ranges.append(r)
    msg.ranges = ranges
    return msg


def make_person(detected=True, horizontal_error=0.0, confidence=0.9, area_ratio=0.12, width=640, height=480, stamp=None):
    from greenhouse_vision_msgs.msg import PersonDetection
    m = PersonDetection()
    if stamp is not None:
        m.stamp = stamp
    m.frame_width, m.frame_height = width, height
    m.detector_fps, m.frame_age_ms, m.inference_ms, m.end_to_end_ms = 11.0, 30.0, 60.0, 90.0
    if detected:
        cx = (horizontal_error * width / 2) + width / 2
        bw = int(math.sqrt(area_ratio * width * height * 0.4))
        bh = int(area_ratio * width * height / max(bw, 1))
        m.detected, m.person_count, m.confidence = True, 1, float(confidence)
        m.x_min, m.x_max = int(cx - bw / 2), int(cx + bw / 2)
        m.y_min, m.y_max = int(height / 2 - bh / 2), int(height / 2 + bh / 2)
        m.center_x, m.center_y = float(cx), height / 2.0
        m.horizontal_error, m.area_ratio = float(horizontal_error), float(area_ratio)
    return m


def person_bearing_deg(horizontal_error, hfov_deg=70.0):
    return -horizontal_error * hfov_deg / 2.0
