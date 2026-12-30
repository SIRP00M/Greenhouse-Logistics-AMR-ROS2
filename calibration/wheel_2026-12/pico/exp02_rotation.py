"""EXP-02 หมุนอยู่กับที่. วัด: actual_deg = มุมที่หมุนได้จริง, center_shift_cm = จุดกลางหุ่นเลื่อนไปเท่าไร"""
from exp_common import drive_steps, run

CASES = [{"direction": d, "target_deg": a} for a in (90, 180, 360) for d in ("cw", "ccw")]


def trial(case, pwm, speed):
    status, seconds, _ = drive_steps([(case["direction"], case["target_deg"])], pwm, speed)
    return status, {"time_s": "%.3f" % seconds if status == "ok" else ""}


run("EXP-02_rotation", ["direction", "target_deg", "control"],
    ["actual_deg", "time_s", "center_shift_cm"], CASES, trial)
