# Canonical Pico (RP2040, MicroPython) firmware: FlySky iBUS manual + USB-serial AUTO + encoders.
# Baseline: Pico/auto_and_manual_control.py (valid syntax, hardware-tuned RC values).
# See docs/FIRMWARE_CHANGES.md in the AMR-Development workspace for what changed and why.
#
# Wheel order EVERYWHERE = FL, FR, RL, RR (host bridge: `MOTOR fl fr rl rr`, `ENC a b c d`).
#
# Upload three files to the Pico: this one as main.py, plus wheels.py and robot_values.py.
# Both MANUAL and AUTO drive the wheels through the closed-loop speed control in wheels.py:
# a command of +-1000 means +-MAX_WHEEL_RAD_S, not a PWM duty.
#
# Runs as main.py (__main__). Importing this module has NO hardware side effects:
# init_hardware() and main() are only called under `if __name__ == "__main__":`.
from machine import Pin, UART
import machine
import sys
import time
import uselect

import wheels
from robot_values import MAX_WHEEL_RAD_S, MAX_WHEEL_ACCEL

# ============================================================
# CONFIG - MODE SWITCH (CH9, iBUS index 8)
# ============================================================
# The Owner has NOT confirmed which end of the CH9 switch is MANUAL / AUTO (the two legacy
# candidates disagree). Until confirmed the firmware reports mode "UNCONFIGURED" and keeps
# motors stopped in EVERY switch position (manual sticks and host MOTOR commands are ignored).
#
# To enable (after checking on the real transmitter with wheels OFF THE GROUND):
#   1. Watch the `RC ...` status line (9th value = CH9) at each switch end.
#   2. Set the two modes below, e.g. LOW_MODE = "MANUAL", HIGH_MODE = "AUTO"
#      (LOW = CH9 <= MODE_LOW_MAX, HIGH = CH9 >= MODE_HIGH_MIN, middle = IDLE).
#   3. Set MODE_SWITCH_CONFIRMED = True. Both modes must be "AUTO"/"MANUAL" and different,
#      otherwise the firmware stays UNCONFIGURED.
MODE_SWITCH_CONFIRMED = False
MODE_SWITCH_LOW_MODE = None     # "AUTO" or "MANUAL" once confirmed
MODE_SWITCH_HIGH_MODE = None    # "AUTO" or "MANUAL" once confirmed
MODE_LOW_MAX = 1300
MODE_HIGH_MIN = 1700

# ============================================================
# CONFIG - WATCHDOG
# ============================================================
# machine.WDT cannot be stopped once started (RP2040 max ~8 s) and would reboot the board
# while someone works in the REPL; it is also unvalidated on hardware. Default OFF: the
# software RC/AUTO timeouts remain the failsafe. Enable after a bench test of the real board.
USE_WDT = False
WDT_TIMEOUT_MS = 2000

# ============================================================
# MOTORS / ENCODERS  -- pins and PIO programs are in wheels.py, directions in robot_values.py
# ============================================================
MAX_COMMAND = 1000
CONTROL_MS = 20              # speed control period; the PWM expires by itself after 80 ms
MIN_WHEEL_RAD_S = 0.2        # slower than this counts as "stop that wheel"

# ============================================================
# FLYSKY IBUS (UART0, GP0 TX / GP1 RX)
# ============================================================
IBUS_UART_ID = 0
IBUS_BAUD = 115200
IBUS_TX_PIN = 0
IBUS_RX_PIN = 1

CH_STRAFE = 0       # CH1
CH_FORWARD = 1      # CH2
CH_ROTATE = 3       # CH4
MODE_CHANNEL = 8    # CH9

# Signs from the tuned candidate ("CH1 reversed, CH4 reversed" in bench testing).
STRAFE_SIGN = -1
FORWARD_SIGN = 1
ROTATE_SIGN = -1

RC_MIN = 1000
RC_CENTER = 1500
RC_MAX = 2000
RC_DEADBAND = 25
CH2_NEUTRAL_LOW = 1490
CH2_NEUTRAL_HIGH = 1600

# ============================================================
# TIMING / LIMITS
# ============================================================
RC_TIMEOUT_MS = 500
AUTO_TIMEOUT_MS = 500
ENC_REPORT_MS = 50
STATUS_REPORT_MS = 200
LOOP_SLEEP_MS = 5
MAX_LINE_LEN = 64            # longer USB lines are discarded up to the next newline
MAX_CHARS_PER_LOOP = 256     # bound USB work per iteration
IBUS_BUF_MAX = 512

# ============================================================
# STATE (created by init_hardware)
# ============================================================
control = None               # wheels.SpeedControl while moving, None while stopped
wheel_target = [0.0] * 4     # ramped speed target, rad/s
last_control = 0
stalled = False              # latched until every command returns to zero
encoder_zero = [0, 0, 0, 0]
ibus = None
usb_poll = None
wdt = None

ibus_buffer = bytearray()
rc_channels = [1500] * 14
last_rc_ms = None

auto_motor_command = [0, 0, 0, 0]
last_auto_command_ms = None
current_mode = None          # mode of the previous/current loop iteration
_line_buf = ""
_line_overflow = False
last_encoder_report = 0
last_status_report = 0


def clamp(value, minimum, maximum):
    if value < minimum:
        return minimum
    if value > maximum:
        return maximum
    return value


# ============================================================
# MOTOR CONTROL
# ============================================================
def stop_all():
    global control
    wheels.stop_all()
    control = None
    for i in range(4):
        wheel_target[i] = 0.0


def set_all_motors(commands):
    """Call every loop while driving. commands: -1000..1000 per wheel."""
    global control, last_control, stalled
    goals = [clamp(c, -MAX_COMMAND, MAX_COMMAND) * MAX_WHEEL_RAD_S / MAX_COMMAND for c in commands]
    goals = [g if abs(g) >= MIN_WHEEL_RAD_S else 0.0 for g in goals]
    if not any(goals):
        stalled = False
        stop_all()
        return
    if stalled:
        return
    now = time.ticks_ms()
    try:
        if control is None:
            control, last_control = wheels.SpeedControl(), now
            return
        elapsed = time.ticks_diff(now, last_control)
        if elapsed < CONTROL_MS:
            return
        last_control = now
        limit = MAX_WHEEL_ACCEL * elapsed / 1000
        for i in range(4):
            wheel_target[i] = 0.0 if not goals[i] else wheel_target[i] + clamp(goals[i] - wheel_target[i], -limit, limit)
        control.step(wheel_target)
    except RuntimeError as error:
        stalled = True
        stop_all()
        print("FAULT STALL", error)


# ============================================================
# ENCODERS
# ============================================================
def read_encoder_ticks():
    return [now - zero for now, zero in zip(wheels.read(), encoder_zero)]


def reset_encoder_ticks():
    encoder_zero[:] = wheels.read()


# ============================================================
# IBUS PARSER
# ============================================================
def parse_ibus():
    """Read UART, validate 32-byte iBUS frames (header 0x20 0x40 + checksum), update rc_channels."""
    global ibus_buffer, last_rc_ms
    n = ibus.any()
    if n:
        data = ibus.read(n)
        if data:
            ibus_buffer.extend(data)
    if len(ibus_buffer) > IBUS_BUF_MAX:
        ibus_buffer = ibus_buffer[-128:]
    while len(ibus_buffer) >= 32:
        if ibus_buffer[0] != 0x20 or ibus_buffer[1] != 0x40:
            idx = ibus_buffer.find(b"\x20", 1)   # skip straight to next candidate header
            ibus_buffer = ibus_buffer[idx:] if idx > 0 else bytearray()
            continue
        packet = ibus_buffer[:32]
        received = packet[30] | (packet[31] << 8)
        calculated = (0xFFFF - (sum(packet[:30]) & 0xFFFF)) & 0xFFFF
        if received != calculated:
            ibus_buffer = ibus_buffer[1:]       # bad checksum: resync one byte
            continue
        ibus_buffer = ibus_buffer[32:]
        for i in range(14):
            rc_channels[i] = packet[2 + i * 2] | (packet[3 + i * 2] << 8)
        last_rc_ms = time.ticks_ms()


# ============================================================
# RC NORMALIZATION / MIXER
# ============================================================
def normalize_rc(value):
    diff = value - RC_CENTER
    if abs(diff) <= RC_DEADBAND:
        return 0.0
    if diff > 0:
        n = diff / (RC_MAX - RC_CENTER)
    else:
        n = diff / (RC_CENTER - RC_MIN)
    return clamp(n, -1.0, 1.0)


def normalize_forward(value):
    # CH2: <1490 backward, 1490..1600 stop, >1600 forward
    if CH2_NEUTRAL_LOW <= value <= CH2_NEUTRAL_HIGH:
        return 0.0
    if value > CH2_NEUTRAL_HIGH:
        return clamp((value - CH2_NEUTRAL_HIGH) / (RC_MAX - CH2_NEUTRAL_HIGH), 0.0, 1.0)
    return clamp(-(CH2_NEUTRAL_LOW - value) / (CH2_NEUTRAL_LOW - RC_MIN), -1.0, 0.0)


def mecanum_mix(forward, strafe, rotate):
    # forward + = forward, strafe + = left, rotate + = CCW
    fl = forward - strafe - rotate
    fr = forward + strafe + rotate
    rl = forward + strafe - rotate
    rr = forward - strafe + rotate
    peak = max(abs(fl), abs(fr), abs(rl), abs(rr), 1.0)
    return [int(fl / peak * MAX_COMMAND), int(fr / peak * MAX_COMMAND),
            int(rl / peak * MAX_COMMAND), int(rr / peak * MAX_COMMAND)]


def get_manual_commands():
    strafe = normalize_rc(rc_channels[CH_STRAFE]) * STRAFE_SIGN
    forward = normalize_forward(rc_channels[CH_FORWARD]) * FORWARD_SIGN
    rotate = normalize_rc(rc_channels[CH_ROTATE]) * ROTATE_SIGN
    return mecanum_mix(forward, strafe, rotate)


# ============================================================
# CONTROL MODE
# ============================================================
def mode_switch_valid():
    return (MODE_SWITCH_CONFIRMED is True
            and MODE_SWITCH_LOW_MODE in ("AUTO", "MANUAL")
            and MODE_SWITCH_HIGH_MODE in ("AUTO", "MANUAL")
            and MODE_SWITCH_LOW_MODE != MODE_SWITCH_HIGH_MODE)


def get_control_mode():
    """FAILSAFE (no/old RC) | UNCONFIGURED (mapping not confirmed) | AUTO | MANUAL | IDLE."""
    if last_rc_ms is None or time.ticks_diff(time.ticks_ms(), last_rc_ms) > RC_TIMEOUT_MS:
        return "FAILSAFE"
    if not mode_switch_valid():
        return "UNCONFIGURED"
    v = rc_channels[MODE_CHANNEL]
    if v <= MODE_LOW_MAX:
        return MODE_SWITCH_LOW_MODE
    if v >= MODE_HIGH_MIN:
        return MODE_SWITCH_HIGH_MODE
    return "IDLE"


# ============================================================
# USB SERIAL (host bridge protocol)
# ============================================================
def process_usb_line(line):
    """Handle one text line. Never raises on bad input; never moves motors unless AUTO."""
    global auto_motor_command, last_auto_command_ms, stalled
    if len(line) > MAX_LINE_LEN:
        return
    parts = line.split()
    if not parts:
        return
    command = parts[0].upper()
    if command == "MOTOR":
        # Only accepted in AUTO; commands sent in other modes are dropped, never queued.
        if current_mode != "AUTO" or len(parts) != 5:
            return
        try:
            values = [int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4])]
        except ValueError:
            return
        auto_motor_command = [int(clamp(v, -MAX_COMMAND, MAX_COMMAND)) for v in values]
        last_auto_command_ms = time.ticks_ms()
    elif command == "STOP":
        auto_motor_command = [0, 0, 0, 0]
        last_auto_command_ms = time.ticks_ms()
        stalled = False
        stop_all()
    elif command == "PING":
        print("PONG")
    elif command == "ENC?":
        t = read_encoder_ticks()
        print("ENC", t[0], t[1], t[2], t[3])
    elif command == "ENC_RESET":
        reset_encoder_ticks()
        print("ENC_RESET_OK")


def read_usb():
    """Non-blocking, bounded: reads at most MAX_CHARS_PER_LOOP chars (never waits for a newline)."""
    global _line_buf, _line_overflow
    budget = MAX_CHARS_PER_LOOP
    while budget and usb_poll.poll(0):
        budget -= 1
        try:
            ch = sys.stdin.read(1)
        except Exception:
            return
        if not ch:
            return
        if ch == "\n":
            line, over = _line_buf, _line_overflow
            _line_buf = ""
            _line_overflow = False
            if not over:
                try:
                    process_usb_line(line)
                except Exception:
                    pass        # malformed input must never take the loop down
        elif not _line_overflow:
            if len(_line_buf) >= MAX_LINE_LEN:
                _line_overflow = True
                _line_buf = ""
            else:
                _line_buf += ch


# ============================================================
# HARDWARE INIT
# ============================================================
def init_hardware():
    """Start PIO encoder counting (motors off), iBUS UART, USB poll; reset all state."""
    global ibus, usb_poll, wdt, control, stalled
    global ibus_buffer, last_rc_ms, auto_motor_command, last_auto_command_ms
    global current_mode, _line_buf, _line_overflow, last_encoder_report, last_status_report
    wheels.setup()
    control, stalled = None, False
    for i in range(4):
        wheel_target[i], encoder_zero[i] = 0.0, 0

    ibus = UART(IBUS_UART_ID, baudrate=IBUS_BAUD, tx=Pin(IBUS_TX_PIN), rx=Pin(IBUS_RX_PIN))
    ibus_buffer = bytearray()
    for i in range(14):
        rc_channels[i] = 1500
    last_rc_ms = None

    usb_poll = uselect.poll()
    usb_poll.register(sys.stdin, uselect.POLLIN)
    _line_buf = ""
    _line_overflow = False

    auto_motor_command = [0, 0, 0, 0]
    last_auto_command_ms = None
    current_mode = None
    now = time.ticks_ms()
    last_encoder_report = now
    last_status_report = now
    wdt = machine.WDT(timeout=WDT_TIMEOUT_MS) if USE_WDT else None


def print_banner():
    print("PICO_READY")
    print("PICO_AUTO_MANUAL_READY")
    print("MODE_SWITCH_CONFIRMED", MODE_SWITCH_CONFIRMED, MODE_SWITCH_LOW_MODE, MODE_SWITCH_HIGH_MODE)


# ============================================================
# MAIN LOOP
# ============================================================
def loop_once():
    global current_mode, auto_motor_command, last_auto_command_ms
    global last_encoder_report, last_status_report, stalled
    parse_ibus()
    mode = get_control_mode()
    if mode != current_mode:
        # New authority: stop and start from a zero command (nothing stale carries over).
        stop_all()
        stalled = False
        auto_motor_command = [0, 0, 0, 0]
        last_auto_command_ms = None
        current_mode = mode
        print("MODE", mode)
    read_usb()      # after mode update so MOTOR lines are judged against the current mode
    now = time.ticks_ms()

    if mode == "MANUAL":
        set_all_motors(get_manual_commands())
    elif (mode == "AUTO" and last_auto_command_ms is not None
          and time.ticks_diff(now, last_auto_command_ms) <= AUTO_TIMEOUT_MS):
        set_all_motors(auto_motor_command)
    else:
        stop_all()  # IDLE, FAILSAFE, UNCONFIGURED, AUTO without fresh command

    if time.ticks_diff(now, last_encoder_report) >= ENC_REPORT_MS:
        last_encoder_report = now
        t = read_encoder_ticks()
        print("ENC", t[0], t[1], t[2], t[3])
    if time.ticks_diff(now, last_status_report) >= STATUS_REPORT_MS:
        last_status_report = now
        print("MODE", mode)
        print("RC", *rc_channels)


def main(max_iterations=None):
    init_hardware()
    print_banner()
    n = 0
    try:
        while max_iterations is None or n < max_iterations:
            loop_once()
            if wdt is not None:
                wdt.feed()
            time.sleep_ms(LOOP_SLEEP_MS)
            n += 1
    except BaseException as e:
        stop_all()
        print("FAULT", repr(e))
        raise
    finally:
        stop_all()


if __name__ == "__main__":
    main()
