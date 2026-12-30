"""Pico wheel characterization: run from Thonny, CSV is saved on the Pico. No Pi, no ROS.

Encoder counting and PWM run in PIO (from wheel_bench.py), not in Python: counting costs no CPU, and a
motor stops by itself about 80 ms after the last drive() call even if Python hangs. So callers must
repeat drive() while moving. That is NOT an emergency stop: keep the hardware one in reach.
Uses both PIO blocks. PWM in the CSV is -1000..1000, wheel order FL, FR, RL, RR (fit_wheels.py format).
"""
import os
import time
from array import array

import rp2
from machine import Pin

from robot_values import MOTOR_DIR, ENCODER_DIR

SAMPLE_MS = 20
REST_MS = 700
WHEELS = ("FL", "FR", "RL", "RR")
MOTOR_PINS = ((6, 7), (2, 3), (8, 9), (4, 5))
ENCODER_PINS = ((12, 13), (10, 11), (17, 16), (14, 15))
STEPS_UP = (6, 9, 12, 15, 20, 30, 40, 50, 60, 80, 90)       # percent
STEPS_FLOOR = (20, 25, 30, 40, 50, 60, 70)    # under load, low PWM may not move at all
MAX_PWM = 91                  # percent; the pulse program cannot go higher
HOLD_PERIODS = 1600           # 50 us each: how long one drive() call lasts (80 ms)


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
    """Counts of FL, FR, RL, RR; forward is positive."""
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


setup()


def plan(kind, limit, single=False):
    for i, wheel in enumerate(WHEELS if kind == "up" else ()):    # one wheel alone means nothing on the floor
        for sign in (1, -1):
            pwm = [0, 0, 0, 0]
            pwm[i] = min(30, limit) * sign
            yield "map_%s_%+d" % (wheel, sign), pwm, 1500
    for only in (range(4) if single else (None,)):
        for level in STEPS_UP if kind == "up" else STEPS_FLOOR:
            if level > limit:
                break
            for sign in (1, -1):
                pwm = [level * sign if only in (None, i) else 0 for i in range(4)]
                yield "step_%+d" % (level * 10 * sign), pwm, 1500


def new_name(kind):
    existing = os.listdir()
    n = 1
    while "wheel_%s_%d.csv" % (kind, n) in existing:
        n += 1
    return "wheel_%s_%d.csv" % (kind, n)


def capture(kind, limit, single=False):
    name = new_name(kind)
    buf = array("i", [0] * (5 * 100))      # one step: ms, 4 counts
    start = time.ticks_ms()
    try:
        with open(name, "w") as f:
            f.write("t,step,pwm_fl,pwm_fr,pwm_rl,pwm_rr,enc_fl,enc_fr,enc_rl,enc_rr,"
                    "mode,err_fl,err_fr,err_rl,err_rr\n")
            for step, pwm, ms in plan(kind, limit, single):
                print(step, " ".join(w for w, p in zip(WHEELS, pwm) if p))
                n = 0
                zero = read()
                begin = due = time.ticks_ms()
                while time.ticks_diff(due, begin) < ms:
                    drive(pwm)
                    buf[n * 5] = time.ticks_diff(time.ticks_ms(), start)
                    for j, v in enumerate(read()):
                        buf[n * 5 + 1 + j] = v
                    n += 1
                    due = time.ticks_add(due, SAMPLE_MS)
                    time.sleep_ms(max(0, time.ticks_diff(due, time.ticks_ms())))
                stop_all()
                time.sleep_ms(REST_MS)
                print("  ticks", [c - z for c, z in zip(read(), zero)])    # 0 = that wheel did not move
                # flash is written only while stopped: a slow write would let the PWM expire
                for k in range(n):
                    row = buf[k * 5:k * 5 + 5]
                    f.write("%.3f,%s,%d,%d,%d,%d,%d,%d,%d,%d,PICO,-1,-1,-1,-1\n" % (    # err -1 = not measured
                        (row[0] / 1000, step) + tuple(p * 10 for p in pwm) + tuple(row[1:])))
                f.flush()      # keep finished steps if the Pico hangs later
        print("SAVED", name)
        print("counts", read())
    finally:
        stop_all()


def hand_count():
    zero = read()
    print("turn one wheel by hand exactly 10 turns; Ctrl+C when done")
    try:
        while True:
            now = read()
            print("FL %d  FR %d  RL %d  RR %d" % tuple(a - b for a, b in zip(now, zero)))
            time.sleep_ms(500)
    except KeyboardInterrupt:
        pass


def record(name):
    """What you saw, next to the capture it belongs to."""
    volt = input("battery volt (Enter = not measured): ").strip()
    notes = input("wheels with wrong name/direction, other notes: ").replace(",", ";")
    new = "measured.csv" not in os.listdir()
    with open("measured.csv", "a") as f:
        if new:
            f.write("capture_file,battery_v,notes\n")
        f.write("%s,%s,%s\n" % (name, volt, notes))


def run(kind, single=False):
    """Confirm, capture, note what you saw. Motors are always stopped on the way out."""
    try:
        default = 30 if kind == "floor" else 15
        limit = int(input("highest PWM percent (Enter = %d): " % default) or default)
        if not 6 <= limit <= 90:
            raise ValueError("percent must be 6 to 90")
        if input("Motors will run up to %d%%. type YES: " % limit) == "YES":
            name = new_name(kind)
            capture(kind, limit, single)
            record(name)
    except KeyboardInterrupt:
        print("EMERGENCY STOP")
    finally:
        stop_all()
        print("ALL MOTORS STOPPED")


def signal_test():
    """Motor power OFF. One drive() with no repeat: the right pin must pulse, then all go LOW by themselves."""
    if input("Motor power must be OFF. type OFF: ") != "OFF":
        return
    pins = [Pin(g) for pair in MOTOR_PINS for g in pair]
    good = True
    try:
        for i, wheel in enumerate(WHEELS):
            for sign in (10, -10):
                want = 2 * i + (0 if sign * MOTOR_DIR[i] > 0 else 1)
                pulsed, late = set(), set()
                drive([sign if j == i else 0 for j in range(4)])
                begin = time.ticks_ms()
                age = 0
                while age < 200:
                    for k, pin in enumerate(pins):
                        if pin.value():
                            (pulsed if age <= 100 else late).add(k)
                    age = time.ticks_diff(time.ticks_ms(), begin)
                ok = pulsed == {want} and not late
                good = good and ok
                print(wheel, "%+d" % sign, "OK" if ok else "FAIL pulsed %s, still on %s" % (pulsed, late))
    finally:
        stop_all()
    print("SIGNAL TEST", "PASSED" if good else "FAILED: do not connect motor power")


def main():
    try:
        while True:
            print("\n1 hand count  2 capture, wheels UP  3 capture, FLOOR (robot moves)  4 wheels UP, one by one"
                  "  5 signal test, motor power OFF  0 exit")
            choice = input("Select: ").strip()
            if choice == "1":
                hand_count()
            elif choice == "5":
                signal_test()
            elif choice in ("2", "3", "4"):
                run("floor" if choice == "3" else "up", choice == "4")
            elif choice == "0":
                break
    except KeyboardInterrupt:
        print("EMERGENCY STOP")
    finally:
        stop_all()
        print("ALL MOTORS STOPPED")


if __name__ == "__main__":
    main()
