"""Transport-neutral robot backend contract (design proposal, Phase 1.7). No GUI, no network gateway.

A future Windows desktop app (PySide6/QML candidate, NOT locked) talks only to RobotBackend.
  SimBackend  : in-process virtual drivetrain (this file) - works with no robot, no ROS, no WSL.
  RosBackend  : NOT IMPLEMENTED (needs Owner approval; would wrap ROS topics behind a gateway on the Pi).
Every state snapshot carries `source` so UIs/loggers can never mix simulated and physical data.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import time

from .drivetrain import DrivetrainConfig, VirtualDrivetrain


@dataclass
class RobotState:
    t_unix: float
    source: str                       # "SIMULATED" | "PHYSICAL"
    mode: str                         # AUTO | MANUAL | IDLE | FAILSAFE | DISCONNECTED
    wheel_ticks: list = field(default_factory=lambda: [0, 0, 0, 0])   # FL FR RL RR
    pose: tuple = (0.0, 0.0, 0.0)     # x, y, yaw (odometry frame)
    cmd_age_s: float = float("inf")   # time since last accepted velocity command
    link_ok: bool = True


class RobotBackend(ABC):
    @abstractmethod
    def connect(self) -> None: ...
    @abstractmethod
    def disconnect(self) -> None: ...
    @abstractmethod
    def send_velocity(self, vx: float, vy: float, wz: float) -> None: ...   # m/s, m/s, rad/s (body frame)
    @abstractmethod
    def stop(self) -> None: ...
    @abstractmethod
    def state(self) -> RobotState: ...


class SimBackend(RobotBackend):
    """Pure-python mock robot. Time is advanced explicitly (step) or by wall clock (tick)."""
    MAX_V, MAX_W, CMD_TIMEOUT = 0.5, 1.5, 0.5     # mirror serial_bridge defaults

    def __init__(self, cfg: DrivetrainConfig | None = None):
        self.dt = VirtualDrivetrain(cfg); self.connected = False
        self._last_cmd = None; self._now = 0.0

    def connect(self): self.connected = True
    def disconnect(self): self.stop(); self.connected = False
    def stop(self): self.dt.stop(); self._last_cmd = None

    def send_velocity(self, vx, vy, wz):
        if not self.connected:
            return
        cfg = self.dt.cfg
        x, y, z = (max(-m, min(m, v)) for v, m in ((vx, self.MAX_V), (vy, self.MAX_V), (wz, self.MAX_W)))
        y /= cfg.strafe_scale_left if y > 0 else cfg.strafe_scale_right
        z *= (cfg.track_width + cfg.wheel_base) / 2
        c = [w / cfg.wheel_radius / cfg.max_wheel_rad_s for w in (x - y - z, x + y + z, x + y - z, x - y + z)]
        p = max(1.0, *(abs(v) for v in c))
        self.dt.set_command([round(v / p * 1000) for v in c]); self._last_cmd = self._now

    def step(self, seconds: float, h: float = 0.005):
        for _ in range(int(seconds / h)):
            self._now += h
            if self._last_cmd is not None and self._now - self._last_cmd > self.CMD_TIMEOUT:
                self.dt.stop()
            self.dt.step(h)

    def state(self):
        age = float("inf") if self._last_cmd is None else self._now - self._last_cmd
        return RobotState(time.time(), "SIMULATED", "AUTO" if self.connected else "DISCONNECTED", list(self.dt.ticks),
                          (self.dt.x, self.dt.y, self.dt.theta), age, self.connected)
