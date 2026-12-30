"""PIO encoder counting, PIO PWM and per-wheel speed control.

Taken from the calibration scripts that ran on the robot (calibration/wheel_2026-12/pico/:
pico_wheel_capture.py, pico_closed_loop.py). The two PIO programs are unchanged.

Encoder counting and PWM run in PIO, so counting costs no CPU and a motor stops by itself about 80 ms
after the last drive() call even if Python hangs. That is NOT an emergency stop. Uses both PIO blocks.
Importing this module touches no hardware: call setup() first.
"""
import gc
import math
import time

import rp2
from machine import Pin

from robot_values import MOTOR_DIR, ENCODER_DIR, TICKS_PER_REV, FF_DEADBAND, FF_GAIN

MOTOR_PINS = ((6, 7), (2, 3), (8, 9), (4, 5))              # BTS7960 RPWM, LPWM
ENCODER_PINS = ((12, 13), (10, 11), (17, 16), (14, 15))    # A, B (RL has A/B swapped on the board)
MAX_PWM = 91                  # percent; the pulse program cannot go higher
HOLD_PERIODS = 1600           # 50 us each: how long one drive() call lasts (80 ms)

# Chosen from wheel_pid_4.csv (wheels up) and used on the floor at "closed 2"
KP = 8.0
KI = 40.0
MAX_CORRECTION = 30.0         # percent; bounds a reversed or noisy encoder
STALL_MS = 500                # driven wheel with no counts this long: stop everything


# 32 words occupy all of PIO0: MOV PC indexes addresses 0..15.
# X = signed count modulo 2^32, Y low two bits = previous state.
@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_LEFT)
def quad():
    jmp("scan")
    jmp("minus")
    jmp("plus")
    jmp("scan")
    jmp("plus")
    jmp("scan")
    jmp("scan")
    jmp("minus")
    jmp("minus")
    jmp("scan")
    jmp("scan")
    jmp("plus")
    jmp("scan")
    jmp("plus")
    jmp("minus")
    jmp("scan")
    label("scan")
    mov(isr, x)
    push(noblock)
    mov(isr, null)
    in_(y, 2)
    in_(pins, 2)
    mov(y, isr)
    mov(pc, isr)
    label("minus")
    jmp(x_dec, "scan")
    jmp("scan")
    label("plus")
    mov(x, invert(x))
    jmp(x_dec, "back")
    label("back")
    mov(x, invert(x))
    jmp("scan")
    nop()
    nop()
    nop()


# One state machine per motor, 100 clocks at 2 MHz = 20 kHz PWM. Each word lasts HOLD_PERIODS,
# then both outputs go LOW until the next word.
@rp2.asm_pio(out_init=(rp2.PIO.OUT_LOW, rp2.PIO.OUT_LOW),
             set_init=(rp2.PIO.OUT_LOW, rp2.PIO.OUT_LOW),
             out_shiftdir=rp2.PIO.SHIFT_RIGHT)
def pulse():
    wrap_target()
    set(pins, 0)
    pull(block)
    label("reload")
    mov(isr, osr)
    out(null, 16)
    out(y, 16)
    label("period")
    mov(osr, isr)
    out(pins, 2)
    out(x, 7)
    label("high")
    jmp(x_dec, "high")
    set(pins, 0)
    out(x, 7)
    label("low")
    jmp(x_dec, "low")
    set(x, 0)
    pull(noblock)
    mov(x, osr)
    jmp(not_x, "old")
    jmp("reload")
    label("old")
    jmp(y_dec, "period")
    wrap()


encoders = []
pulses = []


def stop_all():
    try:
        for sm in pulses:
            sm.active(0)
    finally:
        for pair in MOTOR_PINS:
            for g in pair:
                Pin(g, Pin.OUT, value=0)
        pulses.clear()


def setup():
    stop_all()
    encoders.clear()
    for block in (0, 1):
        rp2.PIO(block).remove_program()
    for i, (a, b) in enumerate(ENCODER_PINS):
        Pin(a, Pin.IN, Pin.PULL_UP)
        Pin(b, Pin.IN, Pin.PULL_UP)
        sm = rp2.StateMachine(i, quad, freq=2000000, in_base=Pin(min(a, b)))
        for word in (0xe020, 0xa0c3, 0x4002, 0xa046):      # x = 0, y = pin state now
            sm.exec(word)
        sm.active(1)
        encoders.append(sm)


def packet(percent):
    # shortcut: whole percent only, use a faster PIO clock if closed loop turns out jerky
    duty = min(round(abs(percent)), MAX_PWM)
    pins = 1 if percent > 0 else 2
    if duty < 3:
        duty, pins = 3, 0                             # both outputs LOW
    return ((HOLD_PERIODS - 1) << 16) | ((MAX_PWM - duty) << 9) | ((duty - 3) << 2) | pins


def drive(percent):
    """Signed percent per wheel, for at most 80 ms. Repeat it to keep moving."""
    if not pulses:
        for i, (r, l) in enumerate(MOTOR_PINS):
            sm = rp2.StateMachine(4 + i, pulse, freq=2000000, out_base=Pin(r), set_base=Pin(r))
            pulses.append(sm)
            sm.active(1)
    for sm, s, d in zip(pulses, percent, MOTOR_DIR):
        sm.put(packet(s * d))


def read():
    """Counts of FL, FR, RL, RR since setup(); forward is positive."""
    values = []
    for sm, (a, b), d in zip(encoders, ENCODER_PINS, ENCODER_DIR):
        for _ in range(sm.rx_fifo()):                 # drop stale samples; "while" never ends, the PIO refills it
            sm.get()
        begin = time.ticks_us()
        while not sm.rx_fifo():
            if time.ticks_diff(time.ticks_us(), begin) > 3000:
                raise RuntimeError("encoder PIO not running")
        raw = (sm.get() ^ 0x80000000) - 0x80000000    # signed 32 bit
        values.append(raw * d * (-1 if a < b else 1))  # PIO reads the lower pin as bit 0
    return values


def clamp(v, limit):
    return max(-limit, min(limit, v))


class SpeedControl:
    """Feedforward + PI per wheel. Make a new one after every stop."""

    def __init__(self):
        self.integral = [0.0] * 4
        self.last = read()
        self.last_us = time.ticks_us()
        self.still_ms = [0] * 4
        self.pwm = [0.0] * 4

    def step(self, targets):
        """targets in rad/s. Raises RuntimeError (motors already stopped) when a driven wheel is not turning."""
        gc.collect()                 # now, not in the middle of read(): that showed up as false speed spikes
        now = time.ticks_us()
        counts = read()
        dt = time.ticks_diff(now, self.last_us) / 1000000
        self.last_us = now
        for i in range(4):
            delta = counts[i] - self.last[i]
            speed = delta * 2 * math.pi / TICKS_PER_REV / dt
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
            error = target - speed
            self.integral[i] = clamp(self.integral[i] + KI * error * dt, MAX_CORRECTION)
            feedforward = FF_DEADBAND[i] + FF_GAIN[i] * abs(target)
            if target < 0:
                feedforward = -feedforward
            self.pwm[i] = clamp(feedforward + clamp(KP * error + self.integral[i], MAX_CORRECTION), MAX_PWM)
        self.last = counts
        drive(self.pwm)
