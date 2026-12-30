"""The two PIO programs in firmware/pico/wheels.py, emulated clock by clock (SIMULATED ONLY).

Emulator taken from calibration/wheel_2026-12/pc/test_pico_sim.py.
"""
import pytest

from amr_testbench.mpy_shim import ShimEnv
from test_firmware_sim import FW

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


@pytest.fixture(scope="module")
def cap():
    env = ShimEnv()
    try:
        yield env.load(str(FW), init=False).wheels
    finally:
        env.close()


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
