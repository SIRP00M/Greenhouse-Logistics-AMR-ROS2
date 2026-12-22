# Firmware candidate audit (Phase 1.1) - read-only, nothing flashed or modified

Repo commit fd5cad3. Reference = Owner-confirmed wiring:
FR motor GP2/3 enc GP10/11 | RR GP4/5 enc GP14/15 | FL GP6/7 enc GP12/13 | RL GP8/9 enc GP17/16 (A=green, B=yellow).

| Candidate | Lines | Syntax (py_compile) | Role / notes |
|---|---|---|---|
| `Pico/4Motortest.py` | 125 | OK | 4-motor PWM test, pins 2-9, 1 kHz, no encoders |
| `Pico/manualcontrolwithflysky.py` | 632 | OK | FlySky iBUS manual only, UART0 GP0/GP1, no USB protocol |
| `Pico/motionwithROS.py` | 164 | OK | USB `PING`/`STOP`/`MOTOR` only; no encoders, no mode logic |
| `Pico/pico_ping_test.py` | 37 | OK | host-side PING test script (pyserial), not firmware |
| `Pico/auto_and_manual_control.py` | 1377 | OK | Full AUTO/MANUAL + encoders + ENC protocol |
| `firmware/pico/main_manual_auto.py` | 1057 | **SyntaxError line 13 `(2, 3)x,`** | Same architecture, different constants |

## Pin maps (both full candidates identical)
Motors (RPWM, LPWM) listed FL,FR,RL,RR = (2,3) (4,5) (6,7) (8,9). Encoders (A,B) FL,FR,RL,RR = (10,11) (12,13) (14,15) (16,17).

| Wheel | Firmware motor | Owner motor | Firmware enc | Owner enc | Match |
|---|---|---|---|---|---|
| FL | 2/3 | 6/7 | 10/11 | 12/13 | NO |
| FR | 4/5 | 2/3 | 12/13 | 10/11 | NO |
| RL | 6/7 | 8/9 | 14/15 | 17/16 | NO |
| RR | 8/9 | 4/5 | 16/17 | 14/15 | NO |

The A/B swap on RL (17/16) also inverts count direction in the firmware's decoder unless handled.
Conclusion: **no candidate matches the confirmed wiring** (`MOTOR_DIR` all +1 in both).

## Behavioural differences between the two full candidates (constants read by AST)
| Item | `Pico/auto_and_manual_control.py` | `firmware/pico/main_manual_auto.py` |
|---|---|---|
| CH9 mode switch (ch index 8) | **low <1300 = MANUAL, high >1700 = AUTO** (`MODE_MANUAL_MAX`, `MODE_AUTO_MIN`) | **low <1300 = AUTO, high >1700 = MANUAL** (`MODE_AUTO_MAX`, `MODE_MANUAL_MIN`) - inverted |
| STRAFE_SIGN / ROTATE_SIGN | -1 / -1 | +1 / +1 |
| RC_DEADBAND | 25 (+ CH2 neutral 1490-1600 window) | 60 |
| Boot banner | not matched by grep | `PICO_AUTO_MANUAL_READY` (bridge only logs `PICO_READY`, harmless) |

## Common to both
- Encoder decoding: 1x, IRQ on A rising edge, direction from B level; ticks/rev is NOT in firmware (host default 1800.0, unverified).
- Serial protocol: `MOTOR a b c d` (4 ints, clamped +-1000), `STOP`, `PING`->`PONG`, `ENC?`->`ENC a b c d`, `ENC_RESET`->`ENC_RESET_OK`; periodic `ENC` every 50 ms, `MODE`/status every 200 ms; case-insensitive command; bad lines silently dropped.
- Modes: AUTO/MANUAL/IDLE/FAILSAFE. `stop_all()` on mode change; AUTO_TIMEOUT_MS=500 and RC_TIMEOUT_MS=500 (no hardware `WDT`: grep finds no machine.WDT use - software timeouts only).
- iBUS: UART0 115200, GP0 TX / GP1 RX (constants identical in both); parser details not compared.

## What this does NOT establish
Which file (if any) is flashed on the robot - no evidence in the repo. Last-commit history suggests `firmware/pico/main_manual_auto.py` is the newest layout but its syntax error means it could not have been flashed as-is. Needs: Owner confirmation / reading the file from the Pico (read-only copy) when the replacement board is available.
