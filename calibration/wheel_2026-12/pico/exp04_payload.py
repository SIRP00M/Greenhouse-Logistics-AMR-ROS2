"""EXP-04 บรรทุกของ: เดินหน้า 2 ม. แล้วหมุน 360 แล้วสไลด์ 1 ม. รันไฟล์นี้หนึ่งครั้งต่อหนึ่งน้ำหนัก"""
from exp_common import ask_number, drive_steps, run

load = input("น้ำหนักบรรทุก kg (ชั่งจริง, 0 = หุ่นเปล่า): ").strip()
float(load)
0

def trial(case, pwm, speed):
    status, seconds, _ = drive_steps([("f", 2)], pwm, speed)
    auto = {"time_2m_s": "%.3f" % seconds if status == "ok" else "", "side_cm": ask_number("side_cm ขวา +")}
    input("วางใหม่สำหรับหมุน 360 แล้วกด Enter: ")
    drive_steps([("cw", 360)], pwm, speed)
    auto["rotation_error_deg"] = ask_number("มุมเกิน(+)/ขาด(-) จาก 360")
    input("วางใหม่สำหรับสไลด์ 1 ม. แล้วกด Enter: ")
    drive_steps([("l", 1)], pwm, speed)
    auto["strafe_ok"] = ask_number("strafe_ok 1 หรือ 0")
    return status, auto


run("EXP-04_payload", ["load_kg", "control"],
    ["time_2m_s", "side_cm", "rotation_error_deg", "strafe_ok"], [{"load_kg": load}], trial)
