# Canonical Pico firmware: `firmware/pico/main_manual_auto.py`

Built from `Pico/auto_and_manual_control.py` (baseline, valid + hardware-tuned looking). `Pico/*.py` untouched (legacy).
Nothing was flashed. All verification is SIMULATED (`testbench/amr_testbench/mpy_shim.py`), not hardware evidence.

## Differences between the two candidates and how each was resolved
| Item | `Pico/auto_and_manual_control.py` | old `firmware/pico/main_manual_auto.py` | Canonical |
|---|---|---|---|
| Syntax | valid | SyntaxError line 13 (`(2, 3)x,`) | valid |
| Motor / encoder pins | 2-9 / 10-17 sequential | same | Owner table (below) |
| CH9 mode | low=MANUAL, high=AUTO | low=AUTO, high=MANUAL | NOT guessed: `MODE_SWITCH_*` config, default unconfirmed |
| STRAFE/ROTATE sign | -1 / -1 (bench-tested comment) | +1 / +1 | -1 / -1 (baseline) |
| Deadband | 25 | 60 | 25 |
| CH2 forward | neutral window 1490-1600 | plain deadband | window 1490-1600 (baseline) |
| Banner | `PICO_AUTO_MANUAL_READY` | same | `PICO_READY` (host logs it) + legacy banner + config line |
| AUTO entry | zeroes cmd | does not zero | zeroes cmd on every mode change |
| MOTOR in non-AUTO | stored (stamped) | stored | dropped |
| USB read | blocking `readline()` | same | non-blocking, per-char, bounded |
| Encoders, UART, timeouts, protocol | identical in both | | kept |

## Wiring applied (order FL, FR, RL, RR)
- `MOTOR_PINS = [(6,7), (2,3), (8,9), (4,5)]`
- `ENCODER_PINS = [(12,13), (10,11), (17,16), (14,15)]` (RL has A=GP17, B=GP16)
- `MOTOR_DIR` all +1; decoding unchanged (1x, IRQ on A rising, B high = +1). No ticks/rev in firmware.

## Behaviour changes
- **Mode switch gate**: `MODE_SWITCH_CONFIRMED=False`, `LOW_MODE=HIGH_MODE=None`. While unconfirmed or mapping invalid/duplicate, mode with valid RC is reported `UNCONFIGURED` (never `AUTO`), motors stay at duty 0 in all CH9 positions. `FAILSAFE` still reported when RC is missing/old. PING / ENC? / ENC_RESET / periodic ENC / MODE / RC still work.
- **MOTOR** accepted only in AUTO and only fresh (<500 ms); every mode change (incl. FAILSAFE/RC reconnect) stops motors and clears the stored command.
- **USB parsing**: char-by-char, max 64-char lines (longer lines discarded up to newline), max 256 chars per loop; a partial line can no longer block the loop (baseline `readline()` would stall with motors running).
- **iBUS parser**: same frame/checksum rules; resync jumps to next 0x20, updates channel list in place.
- **Fault handling**: `main()` wraps the loop; any exception (incl. KeyboardInterrupt) -> `stop_all()`, prints `FAULT ...`, re-raises. `stop_all()` writes duty 0 to all 8 PWM channels directly.
- **IRQ**: closures capture bound `pin.value` + tick list (no allocation per edge). Loop sleep 5 ms.
- **Structure**: no module-level hardware init. `init_hardware()`, `loop_once()`, `main(max_iterations=None)` under `if __name__ == "__main__"`.
- **WDT**: `USE_WDT=False` by default (cannot be stopped once started, reboots the board during REPL work, unvalidated on hardware). Fed only from `main()` when enabled.

## How to confirm the mode switch (Owner, on hardware, wheels off the ground)
1. Flash, open USB serial, read the `RC ...` line (9th value = CH9) with the switch at each end.
2. Decide which end is MANUAL and which AUTO (LOW = CH9 <= 1300, HIGH = CH9 >= 1700, middle = IDLE).
3. Edit the CONFIG block: `MODE_SWITCH_LOW_MODE`, `MODE_SWITCH_HIGH_MODE` (`"AUTO"`/`"MANUAL"`, different), then `MODE_SWITCH_CONFIRMED = True`.

## Not validated on hardware
Which candidate (if any) was flashed; motor polarity per wheel; encoder count sign per wheel (RL A/B swapped); ticks/rev; RC signs/mixer directions; PWM 20 kHz with BTS7960; MicroPython behaviour of `sys.stdin.read(1)` + `uselect.poll` on USB CDC; WDT; host `serial_bridge` handling of the new `UNCONFIGURED` mode string and extra banner lines (assumed ignored/logged; lead to verify).

## Tests
`testbench/tests/test_firmware_static.py`, `test_firmware_sim.py` (32 tests, all pass): pins, wheel order, PWM 0 at init, unconfirmed gate, both confirmed orientations, timeouts, stale command, malformed/overlong lines, ENC mapping, iBUS checksum, loop exception, WDT feed.

## 2026-12-31: closed-loop wheel control merged in (NOT flashed)
The calibration code that ran on the robot (`calibration/wheel_2026-12/pico/`) is now part of the canonical firmware.
Upload three files: `main_manual_auto.py` (as `main.py`), `wheels.py`, `robot_values.py`.

| Item | Before | Now |
|---|---|---|
| Encoders | 1x, IRQ on A | 4x in PIO, 7392 ticks/rev, forward positive |
| Motors | open-loop PWM duty, `MOTOR_DIR` all +1 | PIO PWM (expires after 80 ms), measured `MOTOR_DIR`/`ENCODER_DIR` `[1,-1,1,-1]` |
| `MOTOR` / full RC stick 1000 | 100 % duty | 4.5 rad/s per wheel (about 0.22 m/s), feedforward + PI, ramp 8 rad/s^2 |
| Stalled wheel | not detected | stops all, prints `FAULT STALL ...`, waits for a zero command |

Unchanged: protocol lines, RC mapping, CH9 confirmation gate (still unconfirmed), timeouts.
The host must run the matching `serial_bridge` / `mecanum_odometry` defaults (same change).
Verified only in simulation (shim + clock-level PIO emulator). The merged file has never run on a Pico.
