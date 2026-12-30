"""EXP-01 เดินหน้า ถอยหลัง สไลด์. วัดด้วยตลับเมตร: side_cm ขวา +, yaw_deg ตามเข็ม +"""
from exp_common import CODES, drive_steps, run

CASES = [{"move": m, "target_cm": cm} for m, cm in (
    ("forward", 100), ("forward", 200), ("forward", 300), ("forward", 400), ("forward", 500),
    ("backward", 100), ("left", 100), ("right", 100))]


def trial(case, pwm, speed):
    status, seconds, reached = drive_steps([(CODES[case["move"]], case["target_cm"] / 100)], pwm, speed)
    return status, {"time_s": "%.3f" % seconds if status == "ok" else "", "odom_cm": "%.1f" % (reached * 100)}


run("EXP-01_linear", ["move", "target_cm", "control"],
    ["along_cm", "side_cm", "yaw_deg", "time_s", "odom_cm"], CASES, trial)
