"""EXP-03 สี่เหลี่ยม 1 ม. วัดจุดจบเทียบจุดเริ่ม: final_x_cm (หน้า +), final_y_cm (ขวา +), heading (ตามเข็ม +)"""
from exp_common import drive_steps, run
from pico_move import sequence

CASES = [{"shape": s, "direction": d} for s in ("traditional", "holonomic") for d in ("cw", "ccw")]


def trial(case, pwm, speed):
    name = ("sqh-" if case["shape"] == "holonomic" else "sqt-") + case["direction"]
    status, seconds, _ = drive_steps(sequence(name, 1), pwm, speed)
    return status, {"time_s": "%.3f" % seconds if status == "ok" else ""}


run("EXP-03_square", ["shape", "direction", "control"],
    ["final_x_cm", "final_y_cm", "heading_error_deg", "time_s"], CASES, trial)
