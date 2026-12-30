"""Static checks of firmware/pico/main_manual_auto.py (simulated/static only)."""
import os, py_compile, pathlib, pytest
from amr_testbench.mpy_shim import ShimEnv

FW = pathlib.Path(os.environ.get("AMR_REPO", pathlib.Path(__file__).resolve().parents[2])) / "firmware/pico/main_manual_auto.py"


@pytest.fixture(scope="module")
def fw():
    env = ShimEnv()
    try:
        yield env.load(str(FW), init=False)
    finally:
        env.close()


def test_py_compile(tmp_path):
    py_compile.compile(str(FW), cfile=str(tmp_path / "x.pyc"), doraise=True)


def test_motor_pins_match_owner_table(fw):
    # wheel order FL, FR, RL, RR
    assert fw.wheels.MOTOR_PINS == ((6, 7), (2, 3), (8, 9), (4, 5))


def test_encoder_pins_match_owner_table(fw):
    assert fw.wheels.ENCODER_PINS == ((12, 13), (10, 11), (17, 16), (14, 15))


def test_no_pin_used_twice(fw):
    pins = [p for pr in fw.wheels.MOTOR_PINS + fw.wheels.ENCODER_PINS for p in pr] + [fw.IBUS_TX_PIN, fw.IBUS_RX_PIN]
    assert len(pins) == len(set(pins))


def test_measured_polarity_and_defaults_safe(fw):
    assert fw.wheels.MOTOR_DIR == fw.wheels.ENCODER_DIR == [1, -1, 1, -1]      # measured 2026-12-26
    assert fw.MAX_WHEEL_RAD_S == 4.5
    assert fw.MODE_SWITCH_CONFIRMED is False
    assert fw.MODE_SWITCH_LOW_MODE is None and fw.MODE_SWITCH_HIGH_MODE is None
    assert (fw.MODE_LOW_MAX, fw.MODE_HIGH_MIN) == (1300, 1700)
    assert (fw.RC_TIMEOUT_MS, fw.AUTO_TIMEOUT_MS) == (500, 500)
    assert (fw.IBUS_UART_ID, fw.IBUS_BAUD, fw.IBUS_TX_PIN, fw.IBUS_RX_PIN) == (0, 115200, 0, 1)


def test_import_has_no_hardware_side_effects():
    env = ShimEnv()
    try:
        env.load(str(FW), init=False)
        from amr_testbench import mpy_shim
        assert mpy_shim.FakeStateMachine.created == [] and mpy_shim.FakePin.instances == []
    finally:
        env.close()
