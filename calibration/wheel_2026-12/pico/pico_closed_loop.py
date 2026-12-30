"""Per-wheel speed control on the Pico. Needs pico_wheel_capture.py on the Pico too.

Fill robot_values.py from fit_wheels.py, then run from Thonny with the wheels UP.
Wheel order FL, FR, RL, RR. Speeds in rad/s, PWM in percent.
"""
import gc
import math
import time
from array import array

from pico_wheel_capture import MAX_PWM, drive, stop_all, read, new_name

from robot_values import TICKS_PER_REV, FF_DEADBAND, FF_GAIN

# ---- chosen from wheel_pid_3.csv (3 / 15 took over a second to settle); confirm on the robot ----
KP = 8.0
KI = 40.0
MAX_CORRECTION = 30.0                # percent; bounds a reversed or noisy encoder
LOOP_MS = 20
STALL_MS = 500                       # driven wheel with no counts this long: stop everything


def clamp(v, limit):
    return max(-limit, min(limit, v))


def check_calib():
    if TICKS_PER_REV <= 0 or min(FF_GAIN) <= 0:
        raise ValueError("fill FF_GAIN in robot_values.py first")


class SpeedControl:
    def __init__(self):
        check_calib()
        self.integral = [0.0] * 4
        self.last = read()
        self.last_us = time.ticks_us()
        self.still_ms = [0] * 4
        self.speed = [0.0] * 4
        self.pwm = [0.0] * 4

    def step(self, targets):
        gc.collect()                 # now, not in the middle of read(): that showed up as false speed spikes
        now = time.ticks_us()
        counts = read()
        dt = time.ticks_diff(now, self.last_us) / 1000000
        self.last_us = now
        for i in range(4):
            delta = counts[i] - self.last[i]
            self.speed[i] = delta * 2 * math.pi / TICKS_PER_REV / dt
            target = targets[i]
            if target == 0:
                self.integral[i] = 0.0
                self.still_ms[i] = 0
                self.pwm[i] = 0.0
                continue
            self.still_ms[i] = self.still_ms[i] + dt * 1000 if delta == 0 else 0
            if self.still_ms[i] >= STALL_MS:
                stop_all()
                raise RuntimeError("wheel %d not turning (stall or dead encoder)" % i)
            error = target - self.speed[i]
            self.integral[i] = clamp(self.integral[i] + KI * error * dt, MAX_CORRECTION)
            feedforward = FF_DEADBAND[i] + FF_GAIN[i] * abs(target)
            if target < 0:
                feedforward = -feedforward
            self.pwm[i] = clamp(feedforward + clamp(KP * error + self.integral[i], MAX_CORRECTION), MAX_PWM)
        self.last = counts
        drive(self.pwm)


def trial(speeds=(2, -2, 3, -3), hold_ms=2000):
    """All wheels through each speed; saves target/measured/pwm to wheel_pid_N.csv."""
    check_calib()
    name = new_name("pid")
    buf = array("f", [0.0] * (10 * (hold_ms // LOOP_MS)))
    try:
        with open(name, "w") as f:
            f.write("t,target,w_fl,w_fr,w_rl,w_rr,pwm_fl,pwm_fr,pwm_rl,pwm_rr\n")
            for index, speed in enumerate(speeds):
                control = SpeedControl()
                due = time.ticks_ms()
                n = hold_ms // LOOP_MS
                for k in range(n):
                    due = time.ticks_add(due, LOOP_MS)
                    time.sleep_ms(max(0, time.ticks_diff(due, time.ticks_ms())))
                    control.step([speed] * 4)
                    row = [index * hold_ms / 1000 + k * LOOP_MS / 1000, speed] + control.speed + control.pwm
                    buf[k * 10:k * 10 + 10] = array("f", row)
                stop_all()
                time.sleep_ms(700)
                for k in range(n):
                    f.write(",".join("%.3f" % v for v in buf[k * 10:k * 10 + 10]) + "\n")
                end = buf[(n - 1) * 10:(n - 1) * 10 + 10]
                print("target", speed, "reached", [round(v, 2) for v in end[2:6]])
        print("SAVED", name)
    finally:
        stop_all()


if __name__ == "__main__":
    if input("Motors will run, wheels UP. type YES: ") == "YES":
        trial()
