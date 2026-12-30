#!/usr/bin/env python3
"""Fit per-wheel feedforward values from a wheel_test.py CSV and print the bridge parameters.

  fit_wheels.py wheel_floor_1.csv

Model: |pwm| = deadband + gain * |rad/s|, least squares over the steady (second) half of each step.
"""
import argparse
import csv
import math

WHEELS = ("fl", "fr", "rl", "rr")


def load(path):
    """[(step name, pwm[4], [(t, ticks[4])])] in file order."""
    segments = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            if not segments or segments[-1][0] != row["step"]:
                segments.append((row["step"], [int(row[f"pwm_{w}"]) for w in WHEELS], []))
            segments[-1][2].append((float(row["t"]), [int(row[f"enc_{w}"]) for w in WHEELS]))
    return segments


def speed(samples, tpr):
    """rad/s per wheel over the second half of a step."""
    half = samples[len(samples) // 2:]
    dt = half[-1][0] - half[0][0]
    return [(half[-1][1][i] - half[0][1][i]) / tpr * 2 * math.pi / dt for i in range(4)]


def line_fit(points):
    n = len(points)
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    slope = (sum((x - mx) * (y - my) for x, y in points) /
             sum((x - mx) ** 2 for x, _ in points))
    return my - slope * mx, slope


def fit(segments, tpr):
    mapping, points = {}, [[], [], [], []]
    for name, pwm, samples in segments:
        if len(samples) < 6:
            continue
        w = speed(samples, tpr)
        if name.startswith("map_"):
            mapping[name] = [round(v, 2) for v in w]
        elif name.startswith("step_"):
            for i in range(4):
                if pwm[i] and abs(w[i]) > 0.3:     # below this the wheel is stalled / in the deadband
                    points[i].append((abs(w[i]), abs(pwm[i])))
    result = {"ff_deadband": [], "ff_gain": [], "max_wheel_rad_s": math.inf, "mapping": mapping}
    for i, p in enumerate(points):
        if len({y for _, y in p}) < 3:
            raise SystemExit(f"wheel {WHEELS[i]}: fewer than 3 moving PWM levels; check wiring/encoder")
        deadband, gain = line_fit(p)
        result["ff_deadband"].append(round(max(deadband, 0.0), 1))
        result["ff_gain"].append(round(gain, 2))
        result["max_wheel_rad_s"] = round(min(result["max_wheel_rad_s"], max(x for x, _ in p)), 2)
    # encoder sign: on an all-wheel forward step a positive command must give positive ticks
    fwd = [speed(s, tpr) for n, pwm, s in segments if n.startswith("step_+") and len(s) >= 6]
    result["encoder_dir"] = [1 if sum(w[i] for w in fwd) >= 0 else -1 for i in range(4)]
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--ticks-per-rev", type=float, default=7392.0)
    a = ap.parse_args()
    r = fit(load(a.csv), a.ticks_per_rev)
    print("# single-wheel check: rad/s of [FL, FR, RL, RR] while only the named motor was driven")
    for name, w in r["mapping"].items():
        print(f"#   {name}: {w}")
    print("# encoder_dir only corrects the count sign. A wheel spinning BACKWARD on + is a wiring/firmware fault.")
    print("pico_motor_bridge:\n  ros__parameters:")
    print("    closed_loop: false          # set true only after a wheels-up trial")
    print(f"    ticks_per_rev: {a.ticks_per_rev}")
    for key in ("encoder_dir", "ff_deadband", "ff_gain", "max_wheel_rad_s"):
        print(f"    {key}: {r[key]}")
    print("\n# paste into robot_values.py (percent units)")
    print(f"TICKS_PER_REV = {a.ticks_per_rev:g}")
    if -1 in r["encoder_dir"]:
        print(f"# WARNING: counts still negative going forward {r['encoder_dir']}: flip those in ENCODER_DIR")
    print(f"FF_DEADBAND = {[round(v / 10, 2) for v in r['ff_deadband']]}")
    print(f"FF_GAIN = {[round(v / 10, 3) for v in r['ff_gain']]}")


if __name__ == "__main__":
    main()
