"""ค่าที่วัดจากหุ่นจริง แก้ไฟล์นี้ไฟล์เดียวแล้วอัปขึ้น Pico. Wheel order: FL, FR, RL, RR."""

# ---- วัดวันนี้ด้วยตลับเมตร (เมตร) ----
WHEEL_DIAMETER = 0.097      # เส้นผ่านศูนย์กลางล้อ
TRACK = 0.260                 # กลางล้อซ้าย ถึง กลางล้อขวา
WHEELBASE = 0.465             # กลางล้อหน้า ถึง กลางล้อหลัง
TICKS_PER_REV = 7392         # 4x count; hand-measured 2026-12-26, 5 turns x 3 per wheel

# ---- ใช้เฉพาะ closed loop: วางผลจาก fit_wheels.py ----
# +1 / -1 per wheel so that "positive" means forward. Right side (FR, RR) is mounted reversed.
MOTOR_DIR = [1, -1, 1, -1]
ENCODER_DIR = [1, -1, 1, -1]
# wheel_floor_2.csv, 2026-12-26: on the floor, 20/25/30 %, 18.3 V
FF_DEADBAND = [6.32, 10.45, 7.08, 8.62]   # percent
FF_GAIN = [8.797, 7.897, 8.73, 8.334]     # percent per rad/s
