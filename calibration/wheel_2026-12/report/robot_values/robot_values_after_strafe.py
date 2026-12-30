"""ค่าที่วัดจากหุ่นจริง แก้ไฟล์นี้ไฟล์เดียวแล้วอัปขึ้น Pico. Wheel order: FL, FR, RL, RR."""

# ---- วัดวันนี้ด้วยตลับเมตร (เมตร) ----
WHEEL_DIAMETER = 0.0996     # ค่าใช้งานจริง จากการวิ่ง 3 ม. หลังสลับล้อหน้า 2026-12-26 (ก่อนสลับล้อ 0.099)
TRACK = 0.2855                # ค่าใช้งานจริงจากไจโร 0.281 ปรับตามล้อใหม่ให้ ticks ต่อองศาเท่าเดิม (ตลับเมตรราว 0.260)
WHEELBASE = 0.465             # กลางล้อหน้า ถึง กลางล้อหลัง
STRAFE_SCALE = {'r': 0.922, 'l': 0.893}   # ระยะจริง / ระยะจาก encoder ตอนสไลด์ 1 ม. ข้างละ 3 รอบ 2026-12-26
TICKS_PER_REV = 7392         # 4x count; hand-measured 2026-12-26, 5 turns x 3 per wheel

# ---- ใช้เฉพาะ closed loop: วางผลจาก fit_wheels.py ----
# +1 / -1 per wheel so that "positive" means forward. Right side (FR, RR) is mounted reversed.
MOTOR_DIR = [1, -1, 1, -1]
ENCODER_DIR = [1, -1, 1, -1]
# wheel_floor_3.csv, 2026-12-26: on the floor, 20 to 50 %, 18.5 V
FF_DEADBAND = [4.08, 6.78, 4.98, 4.96]   # percent
FF_GAIN = [9.975, 9.677, 9.749, 10.062]   # percent per rad/s
