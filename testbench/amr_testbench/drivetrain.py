"""Lightweight kinematic mecanum drivetrain. SIMULATED: no torque, slip, load or battery model.

Parameter provenance: see PARAM_SOURCE. Geometry was measured on the robot; motor lag, directions and deadband are
assumptions, so results are still SIMULATED.
Wheel order everywhere: FL, FR, RL, RR. Command mix matches serial_bridge (fl=x-y-z, fr=x+y+z, rl=x+y-z, rr=x-y+z).
"""
import math
from dataclasses import dataclass, field


@dataclass
class DrivetrainConfig:
    ticks_per_rev: float = 7392.0                # measured 2026-12-26 (4x count)
    wheel_radius: float = 0.0498                 # measured, effective
    track_width: float = 0.2855                  # measured, effective
    wheel_base: float = 0.465                    # measured
    strafe_scale_left: float = 0.893             # measured: real / wheel distance
    strafe_scale_right: float = 0.922
    max_wheel_rad_s: float = 4.5                 # firmware MAX_WHEEL_RAD_S: wheel speed at |cmd|=1000
    motor_lag_s: float = 0.15                    # ASSUMPTION: first-order speed lag
    wheel_dir: list = field(default_factory=lambda: [1, 1, 1, 1])    # +1: positive cmd => forward roll
    encoder_dir: list = field(default_factory=lambda: [1, 1, 1, 1])  # +1: forward roll => ticks increase
    deadband_cmd: int = 0                        # ASSUMPTION: no stiction


PARAM_SOURCE = {
    "ticks_per_rev": "measured-2026-12-26", "wheel_radius": "measured-2026-12-26",
    "track_width": "measured-2026-12-26", "wheel_base": "measured-2026-12-26",
    "strafe_scale_left": "measured-2026-12-26", "strafe_scale_right": "measured-2026-12-26",
    "max_wheel_rad_s": "firmware-limit", "motor_lag_s": "assumption", "wheel_dir": "assumption",
    "encoder_dir": "assumption", "deadband_cmd": "assumption",
}


class VirtualDrivetrain:
    def __init__(self, cfg: DrivetrainConfig | None = None):
        self.cfg = cfg or DrivetrainConfig()
        self.cmd = [0, 0, 0, 0]
        self.w = [0.0] * 4              # wheel angular velocity (rad/s, forward positive)
        self.angle = [0.0] * 4          # accumulated wheel angle (rad)
        self._tick_frac = [0.0] * 4
        self.ticks = [0, 0, 0, 0]
        self.x = self.y = self.theta = 0.0   # ideal ground-truth pose from wheel kinematics

    def set_command(self, cmd):
        self.cmd = [int(c) for c in cmd]

    def stop(self):
        self.cmd = [0, 0, 0, 0]

    def reset_ticks(self):
        self.ticks = [0, 0, 0, 0]
        self._tick_frac = [0.0] * 4

    def step(self, dt: float):
        c = self.cfg
        a = 1.0 if c.motor_lag_s <= 0 else 1.0 - math.exp(-dt / c.motor_lag_s)
        for i in range(4):
            cmd = 0 if abs(self.cmd[i]) <= c.deadband_cmd else self.cmd[i]
            target = cmd / 1000.0 * c.max_wheel_rad_s * c.wheel_dir[i]
            self.w[i] += (target - self.w[i]) * a
            dang = self.w[i] * dt
            self.angle[i] += dang
            self._tick_frac[i] += dang * c.encoder_dir[i] * c.ticks_per_rev / (2 * math.pi)
            whole = int(self._tick_frac[i])
            self.ticks[i] += whole
            self._tick_frac[i] -= whole
        vx, vy, wz = self.body_velocity()
        self.x += (vx * math.cos(self.theta) - vy * math.sin(self.theta)) * dt
        self.y += (vx * math.sin(self.theta) + vy * math.cos(self.theta)) * dt
        self.theta += wz * dt

    def body_velocity(self):
        c = self.cfg
        r = c.wheel_radius
        fl, fr, rl, rr = (w * r for w in self.w)
        k = c.track_width / 2 + c.wheel_base / 2
        vy = (-fl + fr + rl - rr) / 4
        vy *= c.strafe_scale_left if vy > 0 else c.strafe_scale_right
        return ((fl + fr + rl + rr) / 4, vy, (-fl + fr - rl + rr) / (4 * k))
