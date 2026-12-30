"""Host-side MicroPython shim: runs the Pico firmware under CPython with fake hardware.

SIMULATED ONLY - exercises firmware logic, never proves behaviour on a real RP2040.
Usage: env = ShimEnv(); fw = env.load(path); env.run(fw, n_iterations) ... env.close()
"""
import importlib.util
import io
import struct
import sys
import time
import types

_PERIOD = 1 << 30


class FakePin:
    IN, OUT = 0, 1
    PULL_UP = 2
    IRQ_RISING, IRQ_FALLING = 8, 4
    instances = []

    def __init__(self, id, mode=None, pull=None):
        self.id, self.level, self.handler = id, 0, None
        FakePin.instances.append(self)

    def value(self, v=None):
        if v is None:
            return self.level
        self.level = v

    def irq(self, trigger=None, handler=None):
        self.handler = handler


class FakePWM:
    instances = []

    def __init__(self, pin):
        self.pin, self._duty, self.max_duty_seen = pin, 0, 0
        FakePWM.instances.append(self)

    def freq(self, f=None):
        pass

    def duty_u16(self, v=None):
        if v is None:
            return self._duty
        self._duty = v
        self.max_duty_seen = max(self.max_duty_seen, v)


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
        FakePin.instances, FakePWM.instances, FakeWDT.instances = [], [], []
        m = types.ModuleType("machine")
        m.Pin, m.PWM, m.UART, m.WDT = FakePin, FakePWM, FakeUART, FakeWDT
        m.disable_irq = lambda: 0
        m.enable_irq = lambda s=0: None
        u = types.ModuleType("uselect")
        u.poll = lambda: FakePoll(lambda: self.stdin)
        u.POLLIN = 1
        for name, mod in (("machine", m), ("uselect", u)):
            self._saved[name] = sys.modules.get(name)
            sys.modules[name] = mod
        for name, fn in (("ticks_ms", self._ticks_ms), ("ticks_diff", self._ticks_diff),
                         ("sleep_ms", self._sleep_ms)):
            self._saved["time." + name] = getattr(time, name, None)
            setattr(time, name, fn)

    # virtual clock -------------------------------------------------
    def _ticks_ms(self):
        return self.now % _PERIOD

    @staticmethod
    def _ticks_diff(a, b):
        return ((a - b + _PERIOD // 2) % _PERIOD) - _PERIOD // 2

    def _sleep_ms(self, ms):
        self.now += ms

    def advance(self, ms):
        self.now += ms

    # firmware ------------------------------------------------------
    def load(self, path, init=True):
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
                self.now += step_ms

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

    @staticmethod
    def pulse_encoder(fw, wheel, b_level, n=1):
        """n rising edges on the wheel's A pin with B held at b_level (IRQ handler invoked)."""
        fw.encoder_b[wheel].level = b_level
        a = fw.encoder_a[wheel]
        for _ in range(n):
            a.handler(a)

    @staticmethod
    def duties(fw):
        return [(r.duty_u16(), l.duty_u16()) for r, l in fw.motors]

    @staticmethod
    def max_duty_seen(fw):
        return max(max(r.max_duty_seen, l.max_duty_seen) for r, l in fw.motors)

    @staticmethod
    def reset_max_duty(fw):
        for r, l in fw.motors:
            r.max_duty_seen = l.max_duty_seen = 0

    def close(self):
        for k, v in self._saved.items():
            if k.startswith("time."):
                n = k[5:]
                if v is None:
                    delattr(time, n)
                else:
                    setattr(time, n, v)
            elif k in ("machine", "uselect"):
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
