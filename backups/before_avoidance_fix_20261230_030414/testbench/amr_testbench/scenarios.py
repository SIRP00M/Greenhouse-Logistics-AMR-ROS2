"""Named, repeatable synthetic scenarios (SIMULATED). A scenario is a list of timed steps; ScenarioPlayer publishes them to /scan, /person_detection."""
import threading, time
from .synthetic import make_scan, make_person, person_bearing_deg

# step: (t_start_s, dict(person=<None|dict>, obstacles=[(robot_deg, half_width_deg, dist_m)], lidar=True|False, camera=True|False))
SCENARIOS = {
    "person_follow_straight": [(0, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0)]))],
    "person_drifts_right": [(0, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0)])),
                            (2, dict(person=dict(horizontal_error=0.5), obstacles=[(person_bearing_deg(0.5), 6, 3.0)]))],
    "person_lost_then_found": [(0, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0)])),
                               (2, dict(person=dict(detected=False), obstacles=[])),
                               (4, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0)]))],
    "obstacle_appears_ahead": [(0, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0)])),
                               (2, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0), (0, 25, 0.25)]))],
    "camera_dropout": [(0, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0)])),
                       (2, dict(camera=False, obstacles=[(0, 6, 3.0)]))],
    "lidar_dropout": [(0, dict(person=dict(horizontal_error=0.0), obstacles=[(0, 6, 3.0)])),
                      (2, dict(lidar=False, person=dict(horizontal_error=0.0)))],
}


class ScenarioPlayer:
    def __init__(self, bench, name, hz=20, lidar_offset_deg=180.0):
        from sensor_msgs.msg import LaserScan
        from greenhouse_vision_msgs.msg import PersonDetection
        self.steps, self.hz, self.off, self.name = SCENARIOS[name], hz, lidar_offset_deg, name
        self.ps, self.pp = bench.pub(LaserScan, "/scan"), bench.pub(PersonDetection, "/person_detection")
        self._stop = threading.Event(); self.t0 = None; self.th = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.t0 = time.monotonic(); self.th.start(); return self

    def _run(self):
        while not self._stop.wait(1 / self.hz):
            t = time.monotonic() - self.t0
            step = [s for ts, s in self.steps if ts <= t][-1]
            if step.get("lidar", True):
                self.ps.publish(make_scan(step.get("obstacles", []), self.off))
            if step.get("camera", True) and step.get("person") is not None:
                self.pp.publish(make_person(**step["person"]))

    def stop(self):
        self._stop.set(); self.th.join(2)
