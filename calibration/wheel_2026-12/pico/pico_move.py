"""Drive a set distance / angle by encoder count and log it. Run from Thonny; needs pico_wheel_capture.py.

Open loop: all wheels get the same PWM and stop when their AVERAGE count reaches the target.
Every move appends one line to moves.csv on the Pico. Measure the real result with tape.
"""
import math
import os
import time

from pico_wheel_capture import drive, stop_all, read

from robot_values import TICKS_PER_REV, WHEEL_DIAMETER, TRACK, WHEELBASE, STRAFE_SCALE

HALF_SUM = (TRACK + WHEELBASE) / 2
MAX_SECONDS = 90              # 5 m is about 121000 ticks
STALL_MS = 500

# FL, FR, RL, RR
MIX = {"f": (1, 1, 1, 1), "b": (-1, -1, -1, -1), "l": (-1, 1, 1, -1), "r": (1, -1, -1, 1),
       "ccw": (-1, 1, -1, 1), "cw": (1, -1, 1, -1)}


def target_ticks(move, amount):
    """amount: metres for f/b/l/r, degrees for cw/ccw."""
    metres = math.radians(amount) * HALF_SUM if move in ("cw", "ccw") else amount
    metres /= STRAFE_SCALE.get(move, 1)      # rollers slip sideways, so the wheels must turn further
    return metres / (math.pi * WHEEL_DIAMETER) * TICKS_PER_REV


def move_once(move, amount, pwm, speed=0):
    """speed > 0 (rad/s): closed loop using pico_closed_loop CALIB; otherwise open loop at pwm percent."""
    control = None
    if speed:
        from pico_closed_loop import SpeedControl, LOOP_MS    # raises ValueError while CALIB is empty
        control = SpeedControl()
    goal = target_ticks(move, amount)
    start = read()
    last, moved_at = start, [time.ticks_ms()] * 4
    begin = stepped = time.ticks_ms()
    status = "ok"
    try:
        while True:
            if not control:
                drive([s * pwm for s in MIX[move]])      # repeat: one drive() lasts only 80 ms
            time.sleep_ms(5)
            now, counts = time.ticks_ms(), read()
            if sum(abs(c - s) for c, s in zip(counts, start)) / 4 >= goal:
                break
            if control and time.ticks_diff(now, stepped) >= LOOP_MS:
                control.step([s * speed for s in MIX[move]])
                stepped = now
            for i in range(4):
                if counts[i] != last[i]:
                    moved_at[i] = now
            last = counts
            if max(time.ticks_diff(now, t) for t in moved_at) > STALL_MS:
                status = "stall"
                break
            if time.ticks_diff(now, begin) > MAX_SECONDS * 1000:
                status = "timeout"
                break
    except KeyboardInterrupt:
        status = "stopped"
    except RuntimeError:                     # closed loop: a driven wheel is not turning
        status = "stall"
    finally:
        stop_all()
    seconds = time.ticks_diff(time.ticks_ms(), begin) / 1000
    time.sleep_ms(700)                       # let it coast; the coast is part of the result
    ticks = [c - s for c, s in zip(read(), start)]
    reached = amount * sum(abs(t) for t in ticks) / 4 / goal
    return status, seconds, ticks, reached


def log(move, amount, pwm, speed, result):
    status, seconds, ticks, reached = result
    setting = ("closed", speed) if speed else ("open", pwm)     # setting: rad/s or PWM percent
    new = "moves.csv" not in os.listdir()
    with open("moves.csv", "a") as f:
        if new:
            f.write("move,target,control,setting,status,time_s,tick_fl,tick_fr,tick_rl,tick_rr,encoder_result\n")
        f.write("%s,%g,%s,%g,%s,%.3f,%d,%d,%d,%d,%.4f\n" % (
            (move, amount) + setting + (status, seconds) + tuple(ticks) + (reached,)))
    print(status, "time %.2fs" % seconds, "ticks", ticks, "encoder says %.3f" % reached)


def sequence(name, side):
    """sqh / sqt = holonomic / traditional square, followed by cw or ccw."""
    cw = name.endswith("cw") and not name.endswith("ccw")
    if name.startswith("sqh"):
        return [(m, side) for m in (("f", "r", "b", "l") if cw else ("f", "l", "b", "r"))]
    return [("f", side), ("cw" if cw else "ccw", 90)] * 4


def main():
    print("f b l r <metres> | cw ccw <degrees> | sqh-cw sqh-ccw sqt-cw sqt-ccw <side m> | 0 exit")
    pwm, speed = 30, 0
    try:
        while True:
            print("control:", "closed %g rad/s" % speed if speed else "open %g%% PWM" % pwm)
            words = input("move (or 'open 30' / 'closed 4'): ").split()
            if words == ["0"]:
                break
            try:
                name, amount = words[0], float(words[1])
                if name == "open":
                    pwm, speed = max(0, min(60, amount)), 0
                    continue
                if name == "closed":
                    try:
                        from pico_closed_loop import check_calib
                        check_calib()
                        speed = max(0, min(8, amount))
                    except (ImportError, ValueError) as error:
                        print("closed loop not ready:", error)
                    continue
                steps = sequence(name, amount) if name in ("sqh-cw", "sqh-ccw", "sqt-cw", "sqt-ccw") else [(name, amount)]
                if amount <= 0 or steps[0][0] not in MIX:
                    raise ValueError
            except (IndexError, ValueError):
                print("example: f 1   or   cw 90")
                continue
            print("moving in 3 s, hand on the emergency stop")
            time.sleep_ms(3000)
            for move, value in steps:
                result = move_once(move, value, pwm, speed)
                log(move, value, pwm, speed, result)
                if result[0] != "ok":
                    break
    except KeyboardInterrupt:
        pass
    finally:
        stop_all()
        print("ALL MOTORS STOPPED")


if __name__ == "__main__":
    main()
