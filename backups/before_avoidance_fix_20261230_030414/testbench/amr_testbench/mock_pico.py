"""Mock Raspberry Pi Pico over a virtual serial PTY. SIMULATED.

Reimplements the host-visible behaviour of firmware/pico/main_manual_auto.py as read from source
(commands, ENC 20 Hz, MODE 5 Hz, AUTO command timeout). It is NOT the real firmware: it cannot prove
that the Pico watchdog / failsafe / IRQ encoder code works on hardware.
"""
import argparse, collections, json, os, pty, random, select, signal, threading, time, tty
from dataclasses import dataclass, field, asdict

from .drivetrain import DrivetrainConfig, VirtualDrivetrain
from .protocol import fmt_enc, fmt_mode, fmt_rc, parse_host_line


@dataclass
class Faults:
    drop_rx_prob: float = 0.0       # host->pico lines silently lost
    drop_tx_prob: float = 0.0       # pico->host lines lost
    malformed_tx_prob: float = 0.0  # pico->host lines corrupted (truncated / garbage)
    delay_tx_ms: float = 0.0        # fixed extra latency on pico->host lines
    silent: bool = False            # connection-loss emulation: ignore input, emit nothing
    seed: int = 1


@dataclass
class MockConfig:
    mode: str = "AUTO"              # AUTO | MANUAL | IDLE | FAILSAFE
    auto_timeout_ms: int = 500      # firmware AUTO_TIMEOUT_MS
    enc_report_ms: int = 50         # firmware ENC_REPORT_MS
    status_report_ms: int = 200     # firmware STATUS_REPORT_MS
    banner: str = "PICO_AUTO_MANUAL_READY"
    send_rc: bool = False
    sim_step_s: float = 0.005
    link: str | None = None         # optional stable symlink to the PTY slave


class MockPico:
    def __init__(self, cfg: MockConfig | None = None, faults: Faults | None = None,
                 drivetrain: VirtualDrivetrain | None = None):
        self.cfg = cfg or MockConfig()
        self.faults = faults or Faults()
        self.dt = drivetrain or VirtualDrivetrain(DrivetrainConfig())
        self.events = []            # (monotonic_s, kind, payload) for tests / run logs
        self.rx_lines = []
        self.motor_cmds = []        # (t, [fl,fr,rl,rr]) accepted MOTOR commands
        self.auto_cmd = [0, 0, 0, 0]
        self._rng = random.Random(self.faults.seed)
        self._txq = collections.deque()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.master = self.slave = None
        self.path = None
        self._thread = None

    # ---- lifecycle
    def start(self):
        self.master, self.slave = pty.openpty()
        tty.setraw(self.slave)
        self.path = os.ttyname(self.slave)
        if self.cfg.link:
            if os.path.lexists(self.cfg.link):
                os.remove(self.cfg.link)
            os.symlink(self.path, self.cfg.link)
        self._t0 = time.monotonic()
        self._last_cmd = self._t0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._emit(self.cfg.banner)
        return self.path

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(2)
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except Exception:
                pass
        if self.cfg.link and os.path.islink(self.cfg.link):
            os.remove(self.cfg.link)

    def _log(self, kind, payload=None):
        self.events.append((time.monotonic(), kind, payload))

    # ---- output with fault injection
    def _emit(self, line):
        f = self.faults
        if f.silent or self._rng.random() < f.drop_tx_prob:
            return
        if self._rng.random() < f.malformed_tx_prob:
            line = self._rng.choice([line[: max(1, len(line) // 2)], "ENC x y z", "\x00\xffgarbage", "MODE", "ENC 1 2 3"])
        self._txq.append((time.monotonic() + f.delay_tx_ms / 1000.0, line))

    def _flush_tx(self):
        now = time.monotonic()
        while self._txq and self._txq[0][0] <= now:
            _, line = self._txq.popleft()
            try:
                os.write(self.master, (line + "\r\n").encode("utf-8", "replace"))
            except OSError:
                return

    # ---- host commands
    def _handle(self, raw):
        self.rx_lines.append((time.monotonic(), raw))
        if self.faults.silent or self._rng.random() < self.faults.drop_rx_prob:
            return
        parsed = parse_host_line(raw)
        if parsed is None:
            self._log("rx_ignored", raw)
            return
        cmd, args = parsed
        now = time.monotonic()
        if cmd == "MOTOR":
            self.auto_cmd = args
            self._last_cmd = now
            self.motor_cmds.append((now, list(args)))
        elif cmd == "STOP":
            self.auto_cmd = [0, 0, 0, 0]
            self._last_cmd = now
            self._log("stop_cmd")
        elif cmd == "PING":
            self._emit("PONG")
        elif cmd == "ENC?":
            self._emit(fmt_enc(self.dt.ticks))
        elif cmd == "ENC_RESET":
            self.dt.reset_ticks()
            self._emit("ENC_RESET_OK")

    def set_mode(self, mode):
        if mode != self.cfg.mode:
            self.cfg.mode = mode
            self.dt.stop()                 # firmware calls stop_all() on mode change
            self._emit(fmt_mode(mode))

    # ---- main loop
    def _run(self):
        buf = b""
        next_step = time.monotonic()
        next_enc = next_status = next_step
        timed_out = False
        while not self._stop.is_set():
            r, _, _ = select.select([self.master], [], [], self.cfg.sim_step_s)
            if r:
                try:
                    buf += os.read(self.master, 4096)
                except OSError:
                    break
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self._handle(line.decode("utf-8", "replace"))
            now = time.monotonic()
            # firmware behaviour: only AUTO mode obeys USB commands; stale command => stop_all()
            if self.cfg.mode == "AUTO":
                if (now - self._last_cmd) * 1000 > self.cfg.auto_timeout_ms:
                    if not timed_out:
                        self._log("auto_timeout_stop")
                        timed_out = True
                    self.dt.stop()
                else:
                    timed_out = False
                    self.dt.set_command(self.auto_cmd)
            else:
                self.dt.stop()
            while next_step <= now:
                self.dt.step(self.cfg.sim_step_s)
                next_step += self.cfg.sim_step_s
            if now >= next_enc:
                self._emit(fmt_enc(self.dt.ticks))
                next_enc = now + self.cfg.enc_report_ms / 1000
            if now >= next_status:
                self._emit(fmt_mode(self.cfg.mode))
                if self.cfg.send_rc:
                    self._emit(fmt_rc([1500, 1500, 1000, 1500, 1500, 1500, 1500, 1500, 1000, 1500]))
                next_status = now + self.cfg.status_report_ms / 1000
            self._flush_tx()


def main():
    ap = argparse.ArgumentParser(description="Run a standalone mock Pico on a PTY")
    ap.add_argument("--link", default="/tmp/amr_mock_pico0")
    ap.add_argument("--mode", default="AUTO")
    ap.add_argument("--faults", default="{}", help='JSON, e.g. {"delay_tx_ms":200}')
    a = ap.parse_args()
    m = MockPico(MockConfig(mode=a.mode, link=a.link), Faults(**json.loads(a.faults)))
    print(f"mock pico at {m.start()} (link {a.link}); SIMULATED", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: m._stop.set())
    try:
        while not m._stop.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    m.stop()


if __name__ == "__main__":
    main()
