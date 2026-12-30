"""Shared loop of the exp0*.py files: drive, ask what you measured, save both as one CSV row.

The CSV has the columns experiments/experiments.py reads, plus status, setting and wheel ticks.
Rounds already in the CSV are skipped, so q then Run again continues where you stopped.
"""
import os
import time

from pico_move import move_once

ROUNDS = 3
SW_VERSION = "pico-s3"
CODES = {"forward": "f", "backward": "b", "left": "l", "right": "r"}
COMMON = ["trial", "date", "data_class", "sw_version", "notes"]
EXTRA = ["status", "setting", "tick_fl", "tick_fr", "tick_rl", "tick_rr"]

ticks_total = [0, 0, 0, 0]


def ask_number(label):
    """Returns the typed text; blank = not measured."""
    while True:
        text = input("  %s: " % label).strip()
        try:
            if text:
                float(text)
            return text
        except ValueError:
            print("  type a number, or just Enter if not measured")


def drive_steps(steps, pwm, speed):
    """(status, driving seconds, result of the last step); stops at the first step that fails."""
    seconds, reached = 0.0, 0.0
    for move, amount in steps:
        status, took, ticks, reached = move_once(move, amount, pwm, speed)
        seconds += took
        for i in range(4):
            ticks_total[i] += abs(ticks[i])
        if status != "ok":
            break
    return status, seconds, reached


def done_rounds(path, header, keys):
    if path not in os.listdir():
        with open(path, "w") as f:
            f.write(",".join(header) + "\n")
        return {}
    counts = {}
    with open(path) as f:
        if f.readline().strip().split(",") != header:
            raise ValueError(path + " has other columns: download it, then delete it from the Pico")
        for line in f:
            row = dict(zip(header, line.strip().split(",")))
            key = tuple(row[k] for k in keys)
            counts[key] = counts.get(key, 0) + 1
    return counts


def choose_control():
    words = input("control: Enter = open 30% | 'open 40' | 'closed 4' : ").split() or ["open", "30"]
    kind, value = words[0], float(words[1])
    if kind == "closed":
        from pico_closed_loop import check_calib
        check_calib()
        return "closed", 30, min(8, value)
    if kind != "open":
        raise ValueError("control must be open or closed")
    return "open", min(60, value), 0


def run(name, conditions, measures, cases, trial):
    control, pwm, speed = choose_control()
    data_class = input("data_class: Enter = field (on the floor) | bench (wheels up): ").strip() or "field"
    if data_class not in ("field", "bench"):
        raise ValueError("data_class must be field or bench")
    path = name + ".csv"
    header = conditions + measures + COMMON + EXTRA
    done = done_rounds(path, header, conditions)
    for case in cases:
        case = dict(case, control=control)
        label = " ".join(str(case[c]) for c in conditions)
        for number in range(done.get(tuple(str(case[c]) for c in conditions), 0) + 1, ROUNDS + 1):
            if input("\n[%s] round %d/%d: place the robot, Enter = go, q = pause: " % (label, number, ROUNDS)) == "q":
                return
            print("moving in 3 s, hand on the emergency stop")
            time.sleep_ms(3000)
            ticks_total[:] = [0, 0, 0, 0]
            status, auto = trial(case, pwm, speed)
            print("robot:", status, auto)
            row = dict(case)
            row.update(auto)
            for column in measures:
                if column not in row:
                    row[column] = ask_number(column)
            row.update(trial=number, data_class=data_class, sw_version=SW_VERSION,
                       date="%04d-%02d-%02d" % time.localtime()[:3], status=status,
                       setting=speed or pwm, tick_fl=ticks_total[0], tick_fr=ticks_total[1],
                       tick_rl=ticks_total[2], tick_rr=ticks_total[3])
            row["notes"] = input("  notes (Enter = none): ").replace(",", ";")
            with open(path, "a") as f:
                f.write(",".join(str(row[c]) for c in header) + "\n")
            print("saved to", path)
    print("all rounds done:", path)
