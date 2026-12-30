"""Wheel odometry on the laptop: cumulative encoder ticks -> x, y, heading. Plain Python, no ROS.

    python pc/odometry.py selftest
    python pc/odometry.py report/moves_2026-12-26.csv report/reference_2026-12-26.csv out.csv

Axes follow ROS (REP 103): x forward, y LEFT, yaw counter-clockwise, metres and radians.
The EXP sheets use the opposite signs: right + and clockwise +.
Ticks are signed so that + is wheel forward, order FL, FR, RL, RR, as pico_wheel_capture.read() returns them.
"""
import csv
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pico"))
sys.dont_write_bytecode = True
from robot_values import STRAFE_SCALE, TICKS_PER_REV, TRACK, WHEEL_DIAMETER, WHEELBASE

METRES_PER_TICK = math.pi * WHEEL_DIAMETER / TICKS_PER_REV
HALF_SUM = (TRACK + WHEELBASE) / 2


def body_motion(ticks):
    """Four tick differences -> (forward m, left m, ccw rad) in the robot's own frame."""
    fl, fr, rl, rr = (t * METRES_PER_TICK for t in ticks)
    left = (-fl + fr + rl - rr) / 4
    left *= STRAFE_SCALE["l" if left > 0 else "r"]
    return (fl + fr + rl + rr) / 4, left, (-fl + fr - rl + rr) / 4 / HALF_SUM


class Odometry:
    def __init__(self, x=0.0, y=0.0, yaw=0.0):
        self.x, self.y, self.yaw = x, y, yaw      # yaw is not wrapped, so a full turn stays visible
        self.last = None

    def update(self, ticks):
        """ticks: running totals, not differences, so a lost message loses no distance."""
        if self.last is not None:
            forward, left, turn = body_motion([a - b for a, b in zip(ticks, self.last)])
            # Constant velocity during the step means an arc, not a straight line.
            s, c = (math.sin(turn) / turn, (1 - math.cos(turn)) / turn) if abs(turn) > 1e-9 else (1.0, turn / 2)
            dx, dy = s * forward - c * left, c * forward + s * left
            self.x += math.cos(self.yaw) * dx - math.sin(self.yaw) * dy
            self.y += math.sin(self.yaw) * dx + math.cos(self.yaw) * dy
            self.yaw += turn
        self.last = list(ticks)
        return self.x, self.y, self.yaw


def wheel_ticks(vx, vy, wz, seconds):
    """Inverse kinematics, for the self-test only."""
    slip = STRAFE_SCALE["l" if vy > 0 else "r"]
    vy, turn = vy / slip, wz * HALF_SUM
    return [v * seconds / METRES_PER_TICK for v in
            (vx - vy - turn, vx + vy + turn, vx + vy - turn, vx - vy + turn)]


def drive(legs, step=0.02):
    """Final pose after legs of (vx, vy, wz, seconds), fed as running totals like the Pico will send."""
    odom, total = Odometry(), [0.0] * 4
    odom.update(total)
    for vx, vy, wz, seconds in legs:
        n = round(seconds / step)
        for _ in range(n):
            total = [a + b for a, b in zip(total, wheel_ticks(vx, vy, wz, seconds / n))]
            odom.update(total)
    return odom.x, odom.y, odom.yaw


def selftest():
    def near(got, want, tol=1e-6):
        assert all(abs(g - w) < tol for g, w in zip(got, want)), (got, want)
    q = math.pi / 2
    near(drive([(0.1, 0, 0, 30)]), (3, 0, 0))
    near(drive([(-0.1, 0, 0, 10)]), (-1, 0, 0))
    near(drive([(0, 0.1, 0, 10)]), (0, 1, 0))                    # left is +y
    near(drive([(0, -0.1, 0, 10)]), (0, -1, 0))
    near(drive([(0, 0, 0.25, 8 * math.pi)]), (0, 0, 2 * math.pi))      # ccw is +
    near(drive([(0.1, 0, 0, 10), (0, 0, q / 5, 5), (0.1, 0, 0, 10)]), (1, 1, q))
    near(drive([(0.1, 0, 0, 10), (0, 0, -q / 5, 5)] * 4), (0, 0, -4 * q))      # traditional square, cw
    near(drive([(0.1, 0, 0, 10), (0, -0.1, 0, 10), (-0.1, 0, 0, 10), (0, 0.1, 0, 10)]), (0, 0, 0))
    near(drive([(0.1, 0, 0.1, 10 * q)]), (1, 1, q))              # quarter circle, radius 1 m
    # An all-axes move, against brute-force integration that shares none of the arc formula.
    x = y = yaw = 0.0
    n = 200000
    for i in range(n):
        a = 0.2 * 10 * (i + 0.5) / n
        x += (0.1 * math.cos(a) - 0.05 * math.sin(a)) * 10 / n
        y += (0.1 * math.sin(a) + 0.05 * math.cos(a)) * 10 / n
    near(drive([(0.1, 0.05, 0.2, 10)]), (x, y, 2.0))
    # Losing messages must not lose distance.
    near(drive([(0.1, 0, 0, 30)], step=5), (3, 0, 0))
    # Directions must match the commands the Pico actually sends.
    for ticks, axis, sign in (((1, 1, 1, 1), 0, 1), ((-1, 1, 1, -1), 1, 1), ((1, -1, -1, 1), 1, -1),
                              ((-1, 1, -1, 1), 2, 1), ((1, -1, 1, -1), 2, -1)):
        motion = body_motion([1000 * t for t in ticks])
        assert motion[axis] * sign > 0 and all(abs(m) < 1e-12 for i, m in enumerate(motion) if i != axis), motion
    print("odometry selftest OK (calculation only, no robot)")


def replay(moves_path, reference_path, out_path):
    """Each logged move starts at 0,0,0. The reference file says which rows were measured, and how."""
    with open(reference_path, encoding="utf-8-sig", newline="") as f:
        reference = {int(r["row"]): r for r in csv.DictReader(f)}
    with open(moves_path, encoding="utf-8-sig", newline="") as f:
        moves = list(csv.DictReader(f))
    out = []
    for number, m in enumerate(moves, 1):
        odom = Odometry()
        odom.update([0] * 4)
        x, y, yaw = odom.update([int(m["tick_" + w]) for w in ("fl", "fr", "rl", "rr")])
        ref = reference.get(number, {})
        main = {"f": x * 100, "b": -x * 100, "l": y * 100, "r": -y * 100,
                "ccw": math.degrees(yaw), "cw": -math.degrees(yaw)}[m["move"]]
        real, gyro = ref.get("real", ""), ref.get("gyro_yaw_deg", "")
        out.append({"row": number, "move": m["move"], "target": m["target"], "control": m["control"],
                    "status": m["status"], "x_cm": "%.2f" % (x * 100), "y_cm": "%.2f" % (y * 100),
                    "yaw_deg": "%.2f" % math.degrees(yaw), "odom": "%.2f" % main, "real": real,
                    "error": "%.2f" % (main - float(real)) if real else "", "gyro_yaw_deg": gyro,
                    "group": ref.get("group", ""), "note": ref.get("note", "")})
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, out[0].keys())
        writer.writeheader()
        writer.writerows(out)
    groups = {}
    for r in out:
        if r["error"]:
            groups.setdefault(r["group"], []).append((float(r["error"]), float(r["real"])))
    print(len(out), "moves ->", out_path)
    for name, rows in groups.items():
        errors = [e for e, _ in rows]
        print("%-14s n=%d  mean error %+.2f  worst %.2f  (%.2f%% of real)" % (
            name, len(rows), sum(errors) / len(rows), max(map(abs, errors)),
            100 * sum(errors) / sum(r for _, r in rows)))


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        selftest()
    elif len(sys.argv) == 4:
        replay(*sys.argv[1:])
    else:
        sys.exit(__doc__)
