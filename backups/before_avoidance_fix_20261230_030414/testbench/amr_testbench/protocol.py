"""Pico<->host line protocol, derived from production source (see docs/FIRMWARE_AUDIT.md).

Host -> Pico : MOTOR fl fr rl rr | STOP | PING | ENC? | ENC_RESET   (order FL FR RL RR, -1000..1000)
Pico -> Host : ENC a b c d | MODE <AUTO|MANUAL|IDLE|FAILSAFE> | RC ch... | PONG | ENC_RESET_OK | PICO_*READY
"""
MAX_COMMAND = 1000
WHEELS = ("FL", "FR", "RL", "RR")


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def parse_host_line(line: str):
    """Mimic firmware process_usb_line: returns (command, args) or None if ignored.
    Firmware upper-cases the command, requires exactly 4 ints for MOTOR, silently drops bad lines."""
    parts = line.strip().split()
    if not parts:
        return None
    cmd = parts[0].upper()
    if cmd == "MOTOR":
        if len(parts) != 5:
            return None
        try:
            vals = [int(p) for p in parts[1:]]
        except ValueError:
            return None
        return cmd, [clamp(v, -MAX_COMMAND, MAX_COMMAND) for v in vals]
    if cmd in ("STOP", "PING", "ENC?", "ENC_RESET"):
        return cmd, []
    return None


def fmt_enc(ticks):
    return "ENC " + " ".join(str(int(t)) for t in ticks)


def fmt_mode(mode):
    return f"MODE {mode}"


def fmt_rc(channels):
    return "RC " + " ".join(str(int(c)) for c in channels)
