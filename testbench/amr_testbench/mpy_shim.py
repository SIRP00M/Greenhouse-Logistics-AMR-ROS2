"""Host-side MicroPython shim: runs the Pico firmware under CPython with fake hardware.

SIMULATED ONLY - exercises firmware logic, never proves behaviour on a real RP2040.
Usage: env = ShimEnv(); fw = env.load(path); env.run(fw, n_iterations) ... env.close()
"""
import importlib.util
import io
import math
import pathlib
import struct
import sys
import time
import types

_PERIOD = 1 << 30


class FakePin:
    IN, OUT = 0, 1
    PULL_UP = 2
    instances = []

    def __init__(self, id, mode=None, pull=None, value=None):
        self.id = id
        FakePin.instances.append(self)
        if mode == FakePin.OUT and Board.current:
            Board.current.pin_taken(id)


class Board:
    """Behaviour of the four motors + encoders behind the two PIO programs (not their instructions,
    those are emulated in tests/test_pico_pio.py). Counts are forward positive, order FL FR RL RR."""

    TPR = 7392
    SIGN = (1, -1, 1, -1)            # as mounted: the right side is mirrored
    PWM_PINS = ((6, 7), (2, 3), (8, 9), (4, 5))
    current = None

    def __init__(self):
        self.us = 0
        self.ticks = [0.0] * 4
        self.pwm = [0] * 4           # last logical percent written
        self.until = [0] * 4         # when that word expires (us)
        self.peak = [0] * 4
        self.follow = True           # False: wheels never turn (stall)
        self.deadband = (4.08, 6.78, 4.98, 4.96)
        self.gain = (9.975, 9.677, 9.749, 10.062)

    def duty(self, i):
        return self.pwm[i] if self.us < self.until[i] else 0

    def speed(self, i):
        d = self.duty(i)
        if not self.follow:
            return 0.0
        return math.copysign(max(0.0, abs(d) - self.deadband[i]) / self.gain[i], d)

    def advance(self, us):
        while us > 0:
            step = min(us, 1000)
            for i in range(4):
                self.ticks[i] += self.speed(i) * step / 1e6 * self.TPR / (2 * math.pi)
            self.us += step
            us -= step

    def pin_taken(self, pin):
        for i, pair in enumerate(self.PWM_PINS):
            if pin in pair:
                self.until[i] = 0


class FakeStateMachine:
    """0-3 count one encoder each, 4-7 are the PWM of one motor."""

    created = []

    def __init__(self, n, program, freq, in_base=None, out_base=None, set_base=None):
        self.n, self.on = n, False
        FakeStateMachine.created.append(self)

    def exec(self, word):
        pass

    def active(self, on):
        self.on = bool(on)

    def rx_fifo(self):
        return 4 if self.on else 0           # the real PIO refills faster than Python drains

    def get(self):
        i = self.n
        lower_pin_is_b = (1, 1, -1, 1)[i] * -1          # read() undoes this: RL has A on the higher pin
        return int(Board.current.ticks[i]) * Board.SIGN[i] * lower_pin_is_b & 0xFFFFFFFF

    def put(self, word):
        assert self.on, "put() on a stopped state machine would block on the real Pico"
        board, i = Board.current, self.n - 4
        high, pins = (word >> 2 & 127) + 3, word & 3
        board.pwm[i] = {0: 0, 1: high, 2: -high}[pins] * Board.SIGN[i]
        board.until[i] = board.us + ((word >> 16) + 1) * 50
        board.peak[i] = max(board.peak[i], abs(board.pwm[i]))


class FakePIO:
    SHIFT_LEFT = SHIFT_RIGHT = OUT_LOW = 0

    def __init__(self, block):
        pass

    def remove_program(self):
        pass


class FakeUART:
    def __init__(self, *a, **k):
        self.rx = bytearray()

    def any(self):
        return len(self.rx)

    def read(self, n=None):
        n = len(self.rx) if n is None else n
        out, self.rx = bytes(self.rx[:n]), self.rx[n:]
        return out or None


class FakeWDT:
    instances = []

    def __init__(self, timeout=5000):
        self.timeout, self.feeds = timeout, 0
        FakeWDT.instances.append(self)

    def feed(self):
        self.feeds += 1


class FakeStdin:
    def __init__(self):
        self.data = ""

    def read(self, n=1):
        out, self.data = self.data[:n], self.data[n:]
        return out


class FakePoll:
    def __init__(self, stdin_getter):
        self._get = stdin_getter

    def register(self, obj, flags):
        pass

    def poll(self, timeout=0):
        return [(None, 1)] if self._get().data else []


def ibus_frame(channels, bad_checksum=False):
    """32-byte FlySky iBUS frame; channels padded with 1500 to 14 values."""
    ch = list(channels) + [1500] * (14 - len(channels))
    body = bytes([0x20, 0x40]) + b"".join(struct.pack("<H", c) for c in ch)
    cs = (0xFFFF - sum(body)) & 0xFFFF
    if bad_checksum:
        cs ^= 0x0001
    return body + struct.pack("<H", cs)


class ShimEnv:
    def __init__(self):
        self.now = 10_000
        self.stdin = FakeStdin()
        self.out = io.StringIO()
        self._saved = {}
        FakePin.instances, FakeStateMachine.created, FakeWDT.instances = [], [], []
        self.board = Board.current = Board()
        m = types.ModuleType("machine")
        m.Pin, m.UART, m.WDT = FakePin, FakeUART, FakeWDT
        r = types.ModuleType("rp2")
        r.PIO, r.StateMachine, r.asm_pio = FakePIO, FakeStateMachine, lambda **k: (lambda fn: fn)
        m.disable_irq = lambda: 0
        m.enable_irq = lambda s=0: None
        u = types.ModuleType("uselect")
        u.poll = lambda: FakePoll(lambda: self.stdin)
        u.POLLIN = 1
        for name, mod in (("machine", m), ("uselect", u), ("rp2", r)):
            self._saved[name] = sys.modules.get(name)
            sys.modules[name] = mod
        for name, fn in (("ticks_ms", self._ticks_ms), ("ticks_us", self._ticks_us), ("ticks_diff", self._ticks_diff),
                         ("sleep_ms", self._sleep_ms)):
            self._saved["time." + name] = getattr(time, name, None)
            setattr(time, name, fn)

    # virtual clock -------------------------------------------------
    def _ticks_ms(self):
        return self.now % _PERIOD

    def _ticks_us(self):
        self.board.advance(5)
        return self.board.us % _PERIOD

    @staticmethod
    def _ticks_diff(a, b):
        return ((a - b + _PERIOD // 2) % _PERIOD) - _PERIOD // 2

    def _sleep_ms(self, ms):
        self.now += ms
        self.board.advance(ms * 1000)

    def advance(self, ms):
        self._sleep_ms(ms)

    # firmware ------------------------------------------------------
    def load(self, path, init=True):
        folder = str(pathlib.Path(path).resolve().parent)
        if folder not in sys.path:
            sys.path.insert(0, folder)
        for name in ("wheels", "robot_values"):       # bind them to this env's fake hardware
            sys.modules.pop(name, None)
        spec = importlib.util.spec_from_file_location("fw_under_test", path)
        fw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fw)
        # pytest swaps sys.stdin/stdout per phase, so bind the fakes inside the firmware namespace
        fw.sys = types.SimpleNamespace(stdin=self.stdin)
        fw.print = lambda *a: self.out.write(" ".join(str(x) for x in a) + "\n")
        if init:
            fw.init_hardware()
        return fw

    def run(self, fw, n=1, step_ms=None):
        """Deterministic main-loop iterations: loop_once + sleep (virtual)."""
        for _ in range(n):
            fw.loop_once()
            if step_ms is None:
                time.sleep_ms(fw.LOOP_SLEEP_MS)
            else:
                self._sleep_ms(step_ms)

    def run_ms(self, fw, ms):
        end = self.now + ms
        while self.now < end:
            self.run(fw)

    # I/O helpers ---------------------------------------------------
    def send_line(self, text):
        self.stdin.data += text + "\n"

    def send_raw(self, text):
        self.stdin.data += text

    def send_ibus(self, fw, channels, bad_checksum=False):
        fw.ibus.rx.extend(ibus_frame(channels, bad_checksum))

    def lines(self):
        return self.out.getvalue().splitlines()

    def clear_out(self):
        self.out.seek(0)
        self.out.truncate()

    def turn_wheel(self, wheel, ticks):
        """Turn a wheel by hand: + is forward."""
        self.board.ticks[wheel] += ticks

    def duties(self, fw):
        """Signed percent per wheel right now, forward positive."""
        return [self.board.duty(i) for i in range(4)]

    def max_duty_seen(self, fw):
        return max(self.board.peak)

    def reset_max_duty(self, fw):
        self.board.peak = [0] * 4

    def close(self):
        for k, v in self._saved.items():
            if k.startswith("time."):
                n = k[5:]
                if v is None:
                    delattr(time, n)
                else:
                    setattr(time, n, v)
            elif k in ("machine", "uselect", "rp2"):
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        for name in ("wheels", "robot_values"):
            sys.modules.pop(name, None)
