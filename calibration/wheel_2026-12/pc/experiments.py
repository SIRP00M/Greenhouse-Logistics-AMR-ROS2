#!/usr/bin/env python3
"""Experiment record sheets and summary (stdlib only).

  python experiments.py init      create sheets/EXP-*.csv (existing files are never overwritten)
  python experiments.py           summarise every filled row into summary.csv
  python experiments.py selftest

A row counts once any measurement column is filled. Keep failed trials; explain them in `notes`.
"""
import csv
import itertools
import math
import pathlib
import statistics
import sys
import tempfile

COMMON = ["trial", "date", "data_class", "sw_version", "notes"]   # data_class: sim | bench | field

# name: (condition columns, measurement columns, rows to pre-fill, derived metrics)
EXPERIMENTS = {
    "EXP-01_linear": (
        ["move", "target_cm", "control"], ["along_cm", "side_cm", "yaw_deg", "time_s", "odom_cm"],
        [("forward", 100), ("forward", 200), ("forward", 300), ("forward", 400), ("forward", 500),
         ("backward", 100), ("left", 100), ("right", 100)],
        {"along_error_cm": lambda r: r["along_cm"] - r["target_cm"],
         "position_error_cm": lambda r: math.hypot(r["along_cm"] - r["target_cm"], r["side_cm"]),
         "along_error_pct": lambda r: (r["along_cm"] - r["target_cm"]) / r["target_cm"] * 100,
         "speed_m_s": lambda r: r["along_cm"] / 100 / r["time_s"],
         "odom_abs_error_cm": lambda r: abs(r["odom_cm"] - r["along_cm"])}),
    "EXP-02_rotation": (
        ["direction", "target_deg", "control"], ["actual_deg", "time_s", "center_shift_cm"],
        [(d, a) for a in (90, 180, 360) for d in ("cw", "ccw")],
        {"angle_error_deg": lambda r: r["actual_deg"] - r["target_deg"],
         "deg_per_s": lambda r: r["actual_deg"] / r["time_s"]}),
    "EXP-03_square": (
        ["shape", "direction", "control"], ["final_x_cm", "final_y_cm", "heading_error_deg", "time_s"],
        [(s, d) for s in ("traditional", "holonomic") for d in ("cw", "ccw")],
        {"position_error_cm": lambda r: math.hypot(r["final_x_cm"], r["final_y_cm"])}),
    "EXP-04_payload": (
        ["load_kg", "control"], ["time_2m_s", "side_cm", "rotation_error_deg", "strafe_ok"],
        [("",)] * 5,   # load_kg left blank
        {"speed_m_s": lambda r: 2 / r["time_2m_s"]}),
    "EXP-05_battery": (
        ["test"], ["duration_min", "trips", "distance_m", "volt_start", "volt_end", "energy_wh"],
        [("idle",), ("perception",), ("drive_empty",), ("drive_loaded",), ("mission",)],
        {"volt_drop": lambda r: r["volt_start"] - r["volt_end"],
         "wh_per_m": lambda r: r["energy_wh"] / r["distance_m"]}),
    # EXP-06 wheel characterisation: pico_wheel_capture.py + fit_wheels.py
    "EXP-07_follow_avoid": (
        ["test", "condition"],
        ["success", "fps", "confidence", "latency_ms", "distance_error_m", "min_clearance_cm", "response_s"],
        [("detect", d) for d in ("1m", "2m", "3m", "4m", "left", "right")]
        + [(t, "-") for t in ("follow_line", "target_stops", "target_lost", "obstacle", "passage")],
        {}),
    "EXP-08_mission": (
        ["route", "load_kg"], ["success", "time_s", "final_error_cm", "interventions"],
        [("A-B", "")],
        {}),
}
REPEATS = 3


def init(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, (conditions, measures, rows, _) in EXPERIMENTS.items():
        path = folder / f"{name}.csv"
        if path.exists():
            print("kept", path)
            continue
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(conditions + measures + COMMON)
            if "control" in conditions:
                rows = [row + (c,) for c in ("open", "closed") for row in rows]
            for row, trial in itertools.product(rows, range(1, REPEATS + 1)):
                w.writerow(list(row) + [""] * len(measures) + [trial] + [""] * (len(COMMON) - 1))
        print("created", path)


def summarise(folder):
    """[experiment, condition, data_class, metric, n, mean, sd, min, max]; data classes are never mixed."""
    out = []
    for name, (conditions, measures, _, derived) in EXPERIMENTS.items():
        path = folder / f"{name}.csv"
        if not path.exists():
            continue
        groups = {}
        with path.open(newline="", encoding="utf-8-sig") as f:
            for line, raw in enumerate(csv.DictReader(f), start=2):
                if not any((raw[m] or "").strip() for m in measures):
                    continue
                if (raw["data_class"] or "").strip() not in ("sim", "bench", "field"):
                    raise SystemExit(f"{path.name} line {line}: data_class must be sim, bench or field")
                row = {}
                for key in measures + conditions:
                    text = (raw[key] or "").strip()
                    try:
                        row[key] = float(text)
                    except ValueError:
                        if text and key in measures:
                            raise SystemExit(f"{path.name} line {line}: {key}={text!r} is not a number")
                for metric, fn in derived.items():
                    try:
                        row[metric] = fn(row)
                    except (KeyError, ZeroDivisionError):      # optional measurement left blank
                        pass
                condition = " ".join((raw[c] or "").strip() for c in conditions)
                group = groups.setdefault((condition, raw["data_class"].strip()), {})
                for key in measures + list(derived):
                    if key in row:
                        group.setdefault(key, []).append(row[key])
        for (condition, data_class), metrics in groups.items():
            for metric, v in metrics.items():
                sd = statistics.stdev(v) if len(v) > 1 else ""
                out.append([name, condition, data_class, metric, len(v), round(statistics.fmean(v), 3),
                            sd if sd == "" else round(sd, 3), min(v), max(v)])
    return out


def selftest():
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        init(d)
        path = d / "EXP-01_linear.csv"
        with path.open(newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        assert len(rows) == 49
        rows[1][3:8] = ["106", "4", "1", "4", ""]
        rows[1][rows[0].index("data_class")] = "bench"
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows(rows)
        result = {r[3]: r[5] for r in summarise(d)}
        assert result["position_error_cm"] == 7.211 and result["along_error_cm"] == 6
        assert "odom_abs_error_cm" not in result
        init(d)
        assert summarise(d), "init must not overwrite filled sheets"
    print("selftest OK")


def main():
    here = pathlib.Path(__file__).parent
    if sys.argv[1:] == ["init"]:
        init(here / "sheets")
    elif sys.argv[1:] == ["selftest"]:
        selftest()
    else:
        rows = summarise(here / "sheets")
        if not rows:
            raise SystemExit("no filled rows in sheets/")
        with (here / "summary.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["experiment", "condition", "data_class", "metric", "n", "mean", "sd", "min", "max"])
            w.writerows(rows)
        print(f"summary.csv: {len(rows)} lines")


if __name__ == "__main__":
    main()
