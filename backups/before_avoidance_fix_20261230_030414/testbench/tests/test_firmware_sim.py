"""Firmware logic simulated under the MicroPython shim (SIMULATED ONLY, not hardware evidence)."""
import os, pathlib, pytest
from amr_testbench.mpy_shim import ShimEnv, ibus_frame

FW = pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2])) / "firmware/pico/main_manual_auto.py"
LOW, MID, HIGH = 1000, 1500, 2000


@pytest.fixture
def env():
    e = ShimEnv()
    yield e
    e.close()


@pytest.fixture
def fw(env):
    return env.load(str(FW))


def confirm(fw, low="MANUAL", high="AUTO"):
    fw.MODE_SWITCH_CONFIRMED, fw.MODE_SWITCH_LOW_MODE, fw.MODE_SWITCH_HIGH_MODE = True, low, high


def rc(env, fw, ch9=MID, ch1=1500, ch2=1500, ch4=1500):
    chans = [1500] * 14
    chans[0], chans[1], chans[3], chans[8] = ch1, ch2, ch4, ch9
    env.send_ibus(fw, chans)


def tick(env, fw, n=1, **kw):
    """Feed a fresh iBUS frame then run one loop iteration, n times."""
    for _ in range(n):
        rc(env, fw, **kw)
        env.run(fw)


def modes(env):
    return [l.split()[1] for l in env.lines() if l.startswith("MODE ")]


def test_pwm_zero_at_init(env, fw):
    assert len(fw.motors) == 4
    assert env.duties(fw) == [(0, 0)] * 4
    assert env.max_duty_seen(fw) == 0


def test_wheel_order_pwm_pins(env, fw):
    # FL, FR, RL, RR -> RPWM pin of each motor object
    assert [r.pin.id for r, l in fw.motors] == [6, 2, 8, 4]
    assert [l.pin.id for r, l in fw.motors] == [7, 3, 9, 5]
    confirm(fw)
    tick(env, fw, ch9=HIGH)
    env.send_line("MOTOR 100 200 300 400")
    tick(env, fw, ch9=HIGH)
    exp = [100, 200, 300, 400]
    assert [r.duty_u16() for r, l in fw.motors] == [v * 65535 // 1000 for v in exp]


@pytest.mark.parametrize("ch9", [LOW, MID, HIGH])
def test_unconfirmed_never_moves_never_auto(env, fw, ch9):
    for _ in range(40):
        env.send_line("MOTOR 1000 1000 1000 1000")
        tick(env, fw, ch9=ch9, ch1=2000, ch2=2000, ch4=2000)
    assert env.max_duty_seen(fw) == 0
    assert set(modes(env)) == {"UNCONFIGURED"}
    # still answers
    env.clear_out()
    env.send_line("PING"); env.send_line("ENC?"); env.send_line("ENC_RESET")
    tick(env, fw, ch9=ch9)
    out = env.lines()
    assert "PONG" in out and "ENC 0 0 0 0" in out and "ENC_RESET_OK" in out


@pytest.mark.parametrize("lo,hi", [("MANUAL", "MANUAL"), ("AUTO", "AUTO"), ("AUTO", None), ("X", "AUTO")])
def test_invalid_mapping_is_unconfigured(env, fw, lo, hi):
    confirm(fw, lo, hi)
    for ch9 in (LOW, MID, HIGH):
        env.send_line("MOTOR 500 500 500 500")
        tick(env, fw, ch9=ch9, ch2=2000)
    assert env.max_duty_seen(fw) == 0 and "AUTO" not in modes(env)


def test_confirmed_flag_alone_not_enough(env, fw):
    fw.MODE_SWITCH_CONFIRMED = True
    tick(env, fw, ch9=HIGH, ch2=2000)
    assert env.max_duty_seen(fw) == 0 and modes(env) == ["UNCONFIGURED"]


@pytest.mark.parametrize("low,high,auto_ch9,man_ch9", [("MANUAL", "AUTO", HIGH, LOW), ("AUTO", "MANUAL", LOW, HIGH)])
def test_confirmed_both_orientations(env, fw, low, high, auto_ch9, man_ch9):
    confirm(fw, low, high)
    tick(env, fw, ch9=MID)
    assert env.lines()[-1] != "MODE AUTO" and fw.current_mode == "IDLE"
    # MANUAL: CH2 forward -> motors move
    tick(env, fw, ch9=man_ch9, ch2=1800)
    assert fw.current_mode == "MANUAL" and env.max_duty_seen(fw) > 0
    # AUTO: no command yet -> stopped; fresh command -> moves
    tick(env, fw, ch9=auto_ch9)
    assert fw.current_mode == "AUTO" and env.duties(fw) == [(0, 0)] * 4
    env.send_line("motor 1000 -1000 0 500")
    tick(env, fw, ch9=auto_ch9)
    assert env.duties(fw) == [(65535, 0), (0, 65535), (0, 0), (32767, 0)]
    # MOTOR in MANUAL/IDLE never moves
    tick(env, fw, ch9=MID)
    env.reset_max_duty(fw)
    env.send_line("MOTOR 1000 1000 1000 1000")
    tick(env, fw, ch9=MID)
    assert env.max_duty_seen(fw) == 0


def test_auto_timeout_500ms(env, fw):
    confirm(fw)
    tick(env, fw, ch9=HIGH)
    env.send_line("MOTOR 300 300 300 300")
    tick(env, fw, ch9=HIGH)
    assert env.duties(fw)[0][0] > 0
    for _ in range(90):               # keep RC alive, advance 450 ms
        tick(env, fw, ch9=HIGH)
    assert env.duties(fw)[0][0] > 0
    for _ in range(30):               # past 500 ms since command
        tick(env, fw, ch9=HIGH)
    assert env.duties(fw) == [(0, 0)] * 4


def test_rc_timeout_failsafe(env, fw):
    confirm(fw)
    tick(env, fw, ch9=LOW, ch2=1900)
    assert env.max_duty_seen(fw) > 0
    env.run_ms(fw, 600)               # no iBUS frames
    assert fw.current_mode == "FAILSAFE" and env.duties(fw) == [(0, 0)] * 4
    assert "MODE FAILSAFE" in env.lines()


def test_mode_change_zeroes_and_no_stale_command(env, fw):
    confirm(fw)
    tick(env, fw, ch9=HIGH)
    env.send_line("MOTOR 500 500 500 500")
    tick(env, fw, ch9=HIGH)
    assert env.duties(fw)[0][0] > 0
    tick(env, fw, ch9=LOW)            # to MANUAL, sticks neutral
    assert env.duties(fw) == [(0, 0)] * 4
    tick(env, fw, ch9=HIGH)           # back to AUTO within 500 ms: old command must NOT re-apply
    assert fw.auto_motor_command == [0, 0, 0, 0] and env.duties(fw) == [(0, 0)] * 4
    # RC loss and reconnect also starts from zero
    env.send_line("MOTOR 500 500 500 500")
    tick(env, fw, ch9=HIGH)
    env.run_ms(fw, 600)
    tick(env, fw, ch9=HIGH)
    assert env.duties(fw) == [(0, 0)] * 4


def test_bad_lines_ignored(env, fw):
    confirm(fw)
    tick(env, fw, ch9=HIGH)
    for bad in ["", "   ", "MOTOR", "MOTOR 1 2 3", "MOTOR 1 2 3 4 5", "MOTOR a b c d", "MOTOR 1.5 2 3 4",
                "FOO", "\x00\xff garbage", "motor\t", "M" * 5000, "MOTOR " + "9" * 3000 + " 1 1 1"]:
        env.send_line(bad)
    tick(env, fw, 60, ch9=HIGH)
    assert env.max_duty_seen(fw) == 0 and fw.last_auto_command_ms is None
    # overlong line that starts like a valid command is discarded entirely
    env.send_line("MOTOR 500 500 500 500" + " " * 200)
    tick(env, fw, 40, ch9=HIGH)
    assert env.max_duty_seen(fw) == 0
    assert len(fw._line_buf) <= fw.MAX_LINE_LEN
    # still works afterwards
    env.send_line("MOTOR 500 500 500 500")
    tick(env, fw, 40, ch9=HIGH)     # backlog drains at MAX_CHARS_PER_LOOP per iteration
    assert env.max_duty_seen(fw) > 0


def test_partial_line_does_not_block_or_grow(env, fw):
    confirm(fw)
    env.send_raw("MOTOR 1000 1000 10")      # no newline
    tick(env, fw, ch9=HIGH)                 # must return (non-blocking)
    env.send_raw("X" * 10_000)
    for _ in range(60):
        tick(env, fw, ch9=HIGH)
    assert len(fw._line_buf) <= fw.MAX_LINE_LEN and env.max_duty_seen(fw) == 0


def test_motor_clamped(env, fw):
    confirm(fw)
    tick(env, fw, ch9=HIGH)
    env.send_line("MOTOR 99999 -99999 5 -5")
    tick(env, fw, ch9=HIGH)
    assert fw.auto_motor_command == [1000, -1000, 5, -5]


def test_stop_command(env, fw):
    confirm(fw)
    tick(env, fw, ch9=HIGH)
    env.send_line("MOTOR 500 500 500 500"); tick(env, fw, ch9=HIGH)
    env.send_line("STOP"); tick(env, fw, ch9=HIGH)
    assert env.duties(fw) == [(0, 0)] * 4


def test_enc_query_order_and_irq_mapping(env, fw):
    # pin ids: FL A12 B13, FR A10 B11, RL A17 B16, RR A14 B15
    assert [(a.id, b.id) for a, b in zip(fw.encoder_a, fw.encoder_b)] == [(12, 13), (10, 11), (17, 16), (14, 15)]
    assert [a.handler is not None for a in fw.encoder_a] == [True] * 4
    env.pulse_encoder(fw, 0, 1, 5)    # FL +5
    env.pulse_encoder(fw, 1, 0, 3)    # FR -3
    env.pulse_encoder(fw, 2, 1, 7)    # RL +7
    env.pulse_encoder(fw, 3, 0, 2)    # RR -2
    env.send_line("ENC?")
    tick(env, fw)
    assert "ENC 5 -3 7 -2" in env.lines()
    env.send_line("enc_reset")
    tick(env, fw)
    assert "ENC_RESET_OK" in env.lines()
    env.clear_out(); env.send_line("ENC?"); tick(env, fw)
    assert "ENC 0 0 0 0" in env.lines()


def test_periodic_enc_and_mode(env, fw):
    env.pulse_encoder(fw, 2, 1, 4)
    env.run_ms(fw, 1000)
    # ENC cadence 50 ms (+- loop quantum), MODE 200 ms, RC lines present
    enc = [l for l in env.lines() if l.startswith("ENC ")]
    assert 18 <= len(enc) <= 20 and all(l == "ENC 0 0 4 0" for l in enc)
    assert 4 <= len([l for l in env.lines() if l == "MODE FAILSAFE"]) <= 6
    rcl = [l for l in env.lines() if l.startswith("RC ")]
    assert rcl and len(rcl[0].split()) == 15


def test_banner(env):
    fw = env.load(str(FW), init=False)
    fw.main(max_iterations=1)
    out = env.lines()
    assert out[0] == "PICO_READY" and "PICO_AUTO_MANUAL_READY" in out


def test_ibus_bad_checksum_rejected(env, fw):
    env.send_ibus(fw, [1500] * 14, bad_checksum=True)
    env.run(fw, 3)
    assert fw.last_rc_ms is None
    # garbage + a good frame afterwards still decodes (resync)
    fw.ibus.rx.extend(b"\x20\x40\x01\x02" + b"\xff" * 10)
    env.send_ibus(fw, [1100 + i for i in range(14)])
    env.run(fw, 2)
    assert fw.last_rc_ms is not None and fw.rc_channels == [1100 + i for i in range(14)]


def test_ibus_buffer_bounded(env, fw):
    fw.ibus.rx.extend(b"\x20" * 100000)
    env.run(fw, 3)
    assert len(fw.ibus_buffer) <= fw.IBUS_BUF_MAX


def test_exception_in_loop_stops_motors(env, fw):
    confirm(fw)
    fw.init_hardware()
    tick(env, fw, ch9=LOW, ch2=1900)
    assert env.max_duty_seen(fw) > 0
    boom = RuntimeError("boom")
    def bad():
        raise boom
    fw.parse_ibus = bad
    fw.init_hardware = lambda: None       # keep motors/state for main()
    with pytest.raises(RuntimeError):
        fw.main(max_iterations=5)
    assert env.duties(fw) == [(0, 0)] * 4
    assert any(l.startswith("FAULT") for l in env.lines())


def test_wdt_optional_and_fed(env):
    fw = env.load(str(FW), init=False)
    from amr_testbench import mpy_shim
    fw.main(max_iterations=3)
    assert mpy_shim.FakeWDT.instances == []
    fw.USE_WDT = True
    fw.main(max_iterations=3)
    assert mpy_shim.FakeWDT.instances[-1].feeds == 3
