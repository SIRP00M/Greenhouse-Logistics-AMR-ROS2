"""Runs the Pico files on the laptop against a simulated board: python test_pico_sim.py

Emulates the two PIO programs clock by clock, then runs capture / move / closed loop on a fake motor.
It proves the logic only. It says nothing about the real wiring, drivers or motors.
"""
import builtins
import contextlib
import io
import math
import os
import pathlib
import sys
import tempfile
import types

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "pico"), str(HERE)]
sys.dont_write_bytecode = True
import fit_wheels

TPR = 7392
DEADBAND, GAIN = 8.0, 6.0            # fake motor: percent, percent per rad/s
M32 = 0xFFFFFFFF


# ---------------------------------------------------------------- PIO emulator
def assemble(fn):
    code, labels = [], {}
    names = {op: (lambda *a, _op=op: code.append((_op,) + a)) for op in
             ("jmp", "mov", "set", "pull", "push", "out", "in_", "nop")}
    names.update(label=lambda n: labels.__setitem__(n, len(code)), wrap_target=lambda: None,
                 wrap=lambda: None, invert=lambda r: ("invert", r))
    for word in ("pins", "pc", "x", "y", "isr", "osr", "null", "block", "noblock", "x_dec", "y_dec", "not_x"):
        names[word] = word
    exec(fn.__code__, names)
    assert len(code) <= 32
    return code, labels


class Pio:
    """Only what quad and pulse use: no delays, no side-set, no autopush."""

    def __init__(self, fn, shift_left=False):
        self.code, self.labels = assemble(fn)
        self.r = dict(x=0, y=0, isr=0, osr=0, null=0)
        self.pc, self.pins_in, self.pins_out, self.left = 0, 0, 0, shift_left
        self.tx, self.rx = [], []

    def clock(self):
        op, *a = self.code[self.pc]
        r, nxt = self.r, self.pc + 1
        if op == "jmp":
            cond, target = a if len(a) == 2 else (None, a[0])
            if cond in ("x_dec", "y_dec"):
                reg = cond[0]
                take = r[reg] != 0
                r[reg] = (r[reg] - 1) & M32
            else:
                take = cond is None or r["x"] == 0
            if take:
                nxt = self.labels[target]
        elif op == "mov":
            v = ~r[a[1][1]] & M32 if isinstance(a[1], tuple) else r[a[1]]
            if a[0] == "pc":
                nxt = v & 31
            else:
                r[a[0]] = v
        elif op == "set":
            if a[0] == "pins":
                self.pins_out = a[1]
            else:
                r[a[0]] = a[1]
        elif op == "pull":
            if self.tx:
                r["osr"] = self.tx.pop(0)
            elif a[0] == "block":
                return
            else:
                r["osr"] = r["x"]
        elif op == "push":
            if len(self.rx) < 4:
                self.rx.append(r["isr"])
            r["isr"] = 0
        elif op == "out":                                    # shift right
            v = r["osr"] & ((1 << a[1]) - 1)
            r["osr"] >>= a[1]
            if a[0] == "pins":
                self.pins_out = v
            elif a[0] != "null":
                r[a[0]] = v
        elif op == "in_":                                    # shift left
            v = self.pins_in if a[0] == "pins" else r[a[0]]
            r["isr"] = ((r["isr"] << a[1]) | (v & ((1 << a[1]) - 1))) & M32
        self.pc = nxt % len(self.code)


# ---------------------------------------------------------------- fake board
class Board:
    us = 0
    w = [0.0] * 4                    # rad/s, forward positive
    turns = [0.0] * 4                # ticks
    until = [0] * 4                  # when each PWM word expires
    pwm = [0.0] * 4                  # logical percent
    locked = set()
    peak = 0


SIGN = (1, -1, 1, -1)


def advance(us):
    end = Board.us + max(1, us)
    while Board.us < end:
        dt = min(1000, end - Board.us)
        Board.us += dt
        for i in range(4):
            p = Board.pwm[i] if Board.us < Board.until[i] else 0
            goal = math.copysign(max(0, abs(p) - DEADBAND) / GAIN, p) if i not in Board.locked else 0
            Board.w[i] += (goal - Board.w[i]) * dt / 40000
            Board.turns[i] += Board.w[i] * dt / 1e6 * TPR / 2 / math.pi


class Pin:
    IN, OUT, PULL_UP = 0, 1, 2

    def __init__(self, n, mode=None, pull=None, value=None):
        self.n = n
        if mode == Pin.OUT:
            for i, base in enumerate((6, 2, 8, 4)):
                if n in (base, base + 1):
                    Board.until[i] = 0

    def value(self):
        advance(3)
        i = {6: 0, 2: 1, 8: 2, 4: 3}[self.n & ~1]
        raw = Board.pwm[i] * SIGN[i]
        return int(Board.us < Board.until[i] and raw != 0 and (raw > 0) == (self.n % 2 == 0)
                   and Board.us % 50 < abs(raw) / 2)


class StateMachine:
    def __init__(self, n, program, freq, in_base=None, out_base=None, set_base=None):
        assert freq == 2000000
        self.n, self.on, self.gets = n, False, 0

    def exec(self, word):
        pass

    def active(self, on):
        self.on = bool(on)

    def rx_fifo(self):
        return 4 if self.on else 0                            # the PIO refills faster than Python can drain

    def get(self):
        if Board.us - getattr(self, "last", -999) > 100:
            self.gets = 0
        self.gets, self.last = self.gets + 1, Board.us
        assert self.gets < 20, "endless FIFO drain: this hangs on the real Pico"
        advance(10)
        i = self.n
        flip = (1, 1, -1, 1)[i] * -1                          # RL has A on the higher pin
        return int(Board.turns[i]) * SIGN[i] * flip & M32

    def put(self, word):
        assert self.on, "put() on a stopped state machine would block"
        i = self.n - 4
        high, pins = (word >> 2 & 127) + 3, word & 3
        assert (word >> 9 & 127) + high == 91
        Board.pwm[i] = {0: 0, 1: high, 2: -high}[pins] * SIGN[i]
        Board.until[i] = Board.us + ((word >> 16) + 1) * 50
        Board.peak = max(Board.peak, high if pins else 0)


def fake_modules():
    pio = type("PIO", (), dict(SHIFT_LEFT=0, SHIFT_RIGHT=1, OUT_LOW=0, __init__=lambda s, n: None,
                               remove_program=lambda s: None))
    clock = types.ModuleType("time")
    clock.ticks_us = lambda: (advance(2), Board.us)[1]
    clock.ticks_ms = lambda: (advance(2), Board.us // 1000)[1]
    clock.ticks_diff = lambda a, b: a - b
    clock.ticks_add = lambda a, b: a + b
    clock.sleep_ms = lambda ms: advance(ms * 1000)
    rp2 = types.ModuleType("rp2")
    rp2.PIO, rp2.StateMachine, rp2.asm_pio = pio, StateMachine, lambda **k: (lambda fn: fn)
    machine = types.ModuleType("machine")
    machine.Pin = Pin
    sys.modules.update(time=clock, rp2=rp2, machine=machine)


def quiet(answers, fn, *args):
    answers, out, real = iter(answers), io.StringIO(), builtins.input
    builtins.input = lambda *_: next(answers)
    try:
        with contextlib.redirect_stdout(out):
            result = fn(*args)
    finally:
        builtins.input = real
    return result, out.getvalue()


# ---------------------------------------------------------------- tests
def test_pulse(cap):
    for percent in (3, 10, 30, 91, 100, -15, 0, 2):
        sm = Pio(cap.pulse)
        sm.tx.append(cap.packet(percent))
        trace = []
        for _ in range(200000):                               # 100 ms
            sm.clock()
            trace.append(sm.pins_out)
        duty = min(abs(percent), 91) if abs(percent) >= 3 else 0
        pin = 1 if percent > 0 else 2
        assert set(trace) == ({0, pin} if duty else {0}), percent
        assert sum(map(bool, trace)) == duty * 1600, (percent, sum(map(bool, trace)))
        if duty:
            assert 79.5 < (len(trace) - 1 - [bool(t) for t in reversed(trace)].index(True)) / 2000 < 80.5
    sm = Pio(cap.pulse)                                       # repeated every 20 ms: no gap (one period per repeat is 103 clocks)
    sm.tx.append(cap.packet(30))
    trace = []
    for k in range(400000):
        if k and k % 40000 == 0:
            sm.tx.append(cap.packet(30))
        sm.clock()
        trace.append(bool(sm.pins_out))
    assert all(27 <= sum(trace[k:k + 100]) <= 30 for k in range(100, 399900, 50))


def test_quad(cap):
    for start in range(4):
        sm = Pio(cap.quad, True)
        ring = (0, 2, 3, 1)                                    # upper pin leads
        pos = ring.index(start)
        sm.r["y"] = sm.pins_in = start
        total = 0
        for step in [1] * 500 + [-1] * 900 + [1, -1] * 50:
            pos, total = pos + step, total + step
            sm.pins_in = ring[pos % 4]
            for _ in range(30):                                # 15 us per edge
                sm.clock()
        sm.rx.clear()
        for _ in range(30):
            sm.clock()
        assert (sm.rx[-1] ^ 0x80000000) - 0x80000000 == total


def test_flow(cap, move, loop):
    _, out = quiet(["OFF"], cap.signal_test)
    assert "SIGNAL TEST PASSED" in out, out

    Board.peak = 0
    quiet(["", "YES", "18.5", ""], cap.run, "up")
    assert Board.peak == 15, "default limit must hold"
    quiet(["50", "YES", "18.5", ""], cap.run, "floor")
    fit = fit_wheels.fit(fit_wheels.load("wheel_floor_1.csv"), TPR)
    assert all(abs(v / 10 - DEADBAND) < 0.3 for v in fit["ff_deadband"]), fit
    assert all(abs(v / 10 - GAIN) < 0.1 for v in fit["ff_gain"]), fit
    assert fit["encoder_dir"] == [1] * 4
    before = Board.peak
    try:
        quiet(["-90", "YES"], cap.run, "up")
        raise AssertionError("negative limit accepted")
    except ValueError:
        assert Board.peak == before

    for name in ("f", "b", "l", "r", "cw", "ccw"):
        status, _, ticks, reached = move.move_once(name, 90 if name.endswith("w") else 1, 30)
        goal = 90 if name.endswith("w") else 1
        assert status == "ok" and goal <= reached < goal * 1.1, (name, status, reached)
        assert [t > 0 for t in ticks] == [s > 0 for s in move.MIX[name]]
    Board.locked = {2}
    assert move.move_once("f", 1, 30)[0] == "stall"
    Board.locked = set()

    loop.FF_DEADBAND[:], loop.FF_GAIN[:] = [6.0] * 4, [5.0] * 4    # deliberately wrong: PI must fix it
    _, out = quiet([], loop.trial)
    reached = [eval(line.split("reached")[1]) for line in out.splitlines() if "reached" in line]
    assert len(reached) == 4 and all(abs(v - t) < 0.4 for row, t in zip(reached, (2, -2, 3, -3)) for v in row), out
    assert move.move_once("f", 1, 0, 4)[0] == "ok"

    cap.drive([30] * 4)                                       # Python "hangs" from here on
    advance(400000)
    assert all(abs(w) < 0.05 for w in Board.w), "motor must stop without Python"


def main():
    fake_modules()
    import pico_wheel_capture as cap
    import pico_move as move
    import pico_closed_loop as loop
    test_pulse(cap)
    print("PWM duty, direction, 80 ms expiry OK")
    test_quad(cap)
    print("encoder x4 count OK")
    here = os.getcwd()
    with tempfile.TemporaryDirectory() as folder:
        os.chdir(folder)
        try:
            test_flow(cap, move, loop)
        finally:
            os.chdir(here)
    print("capture, fit, move, closed loop, hang stop OK (simulated only)")


if __name__ == "__main__":
    main()
