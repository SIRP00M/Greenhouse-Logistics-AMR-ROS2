"""Values measured on the robot (2026-12-26, calibration/wheel_2026-12/). Upload to the Pico with main.py.

Wheel order everywhere: FL, FR, RL, RR. Speeds in rad/s, PWM in percent.
The ROS defaults (serial_bridge, mecanum_odometry) repeat the geometry below and must match it.
"""

WHEEL_DIAMETER = 0.0996      # effective, from 3 m floor runs
TRACK = 0.2855               # effective, from gyro turns (tape: about 0.260)
WHEELBASE = 0.465
STRAFE_SCALE = {"r": 0.922, "l": 0.893}     # real distance / encoder distance when strafing
TICKS_PER_REV = 7392         # 4x count, hand measured

# +1 / -1 per wheel so that "positive" means forward. The right side is mounted reversed.
MOTOR_DIR = [1, -1, 1, -1]
ENCODER_DIR = [1, -1, 1, -1]

# wheel_floor_3.csv: on the floor, 20 to 50 %, 18.5 V
FF_DEADBAND = [4.08, 6.78, 4.98, 4.96]      # percent
FF_GAIN = [9.975, 9.677, 9.749, 10.062]     # percent per rad/s

# shortcut: the top of the measured range (about 0.22 m/s), raise only after checking distances again.
MAX_WHEEL_RAD_S = 4.5        # what MOTOR 1000 and a full RC stick mean
MAX_WHEEL_ACCEL = 8.0        # rad/s per second, speeding up and slowing down (a stop is immediate)
