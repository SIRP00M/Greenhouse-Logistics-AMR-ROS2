from machine import Pin, PWM, UART
import machine
import sys
import time
import uselect


# ============================================================
# MOTOR CONFIG
# ============================================================

MOTOR_PINS = [
    (2, 3)x,    # FL
    (4, 5),    # FR
    (6, 7),    # RL
    (8, 9),    # RR
]

MOTOR_DIR = [
    1,   # FL
    1,   # FR
    1,   # RL
    1,   # RR
]

PWM_FREQ = 20000
MAX_COMMAND = 1000


# ============================================================
# ENCODERS
# ============================================================

ENCODER_PINS = [
    (10, 11),   # FL A/B
    (12, 13),   # FR A/B
    (14, 15),   # RL A/B
    (16, 17),   # RR A/B
]

encoder_a = []
encoder_b = []

encoder_ticks = [
    0,
    0,
    0,
    0,
]


# ============================================================
# FLYSKY IBUS
# ============================================================

# Receiver iBUS signal -> GP1
#
# UART0
# GP0 = TX
# GP1 = RX

IBUS_UART_ID = 0
IBUS_BAUD = 115200

IBUS_TX_PIN = 0
IBUS_RX_PIN = 1


# ============================================================
# RC CHANNEL MAPPING
# ============================================================

# iBUS array starts from index 0:
#
# CH1 -> 0
# CH2 -> 1
# CH3 -> 2
# CH4 -> 3
# ...
# CH9 -> 8

CH_STRAFE = 0
CH_FORWARD = 1
CH_THROTTLE = 2       # read/report only
CH_ROTATE = 3

MODE_CHANNEL = 8      # CH9


# ============================================================
# MANUAL DIRECTION
# ============================================================

# Change to -1 if an axis is reversed.

STRAFE_SIGN = 1
FORWARD_SIGN = 1
ROTATE_SIGN = 1


# ============================================================
# RC CALIBRATION
# ============================================================

RC_MIN = 1000
RC_CENTER = 1500
RC_MAX = 2000

RC_DEADBAND = 60


# ============================================================
# CH9 MODE
# ============================================================

# CH9 LOW
# <= 1300
# -> AUTO
#
# CH9 MIDDLE
# 1300 - 1700
# -> IDLE
#
# CH9 HIGH
# >= 1700
# -> MANUAL

MODE_AUTO_MAX = 1300
MODE_MANUAL_MIN = 1700


# ============================================================
# FAILSAFE
# ============================================================

# FlySky signal timeout
RC_TIMEOUT_MS = 500

# ROS / RPi AUTO command timeout
AUTO_TIMEOUT_MS = 500


# ============================================================
# REPORTING
# ============================================================

# Encoder -> ROS
ENC_REPORT_MS = 50       # 20 Hz

# MODE + RC status
STATUS_REPORT_MS = 200   # 5 Hz


# ============================================================
# MOTOR INITIALIZATION
# ============================================================

motors = []

for rpwm_pin, lpwm_pin in MOTOR_PINS:

    rpwm = PWM(
        Pin(rpwm_pin)
    )

    lpwm = PWM(
        Pin(lpwm_pin)
    )

    rpwm.freq(PWM_FREQ)
    lpwm.freq(PWM_FREQ)

    rpwm.duty_u16(0)
    lpwm.duty_u16(0)

    motors.append(
        (rpwm, lpwm)
    )


def clamp(value, minimum, maximum):

    if value < minimum:
        return minimum

    if value > maximum:
        return maximum

    return value


def set_motor(index, command):

    command = int(
        clamp(
            command,
            -MAX_COMMAND,
            MAX_COMMAND,
        )
    )

    command *= MOTOR_DIR[index]

    duty = int(
        abs(command)
        * 65535
        / MAX_COMMAND
    )

    rpwm, lpwm = motors[index]

    if command > 0:

        rpwm.duty_u16(duty)
        lpwm.duty_u16(0)

    elif command < 0:

        rpwm.duty_u16(0)
        lpwm.duty_u16(duty)

    else:

        rpwm.duty_u16(0)
        lpwm.duty_u16(0)


def set_all_motors(commands):

    for i in range(4):

        set_motor(
            i,
            commands[i],
        )


def stop_all():

    set_all_motors(
        [0, 0, 0, 0]
    )


# ============================================================
# ENCODER INITIALIZATION
# ============================================================

for a_pin, b_pin in ENCODER_PINS:

    encoder_a.append(
        Pin(
            a_pin,
            Pin.IN,
            Pin.PULL_UP,
        )
    )

    encoder_b.append(
        Pin(
            b_pin,
            Pin.IN,
            Pin.PULL_UP,
        )
    )


def make_encoder_callback(index):

    def callback(pin):

        if encoder_b[index].value():

            encoder_ticks[index] += 1

        else:

            encoder_ticks[index] -= 1

    return callback


encoder_callbacks = []

for i in range(4):

    callback = make_encoder_callback(i)

    encoder_callbacks.append(callback)

    encoder_a[i].irq(
        trigger=Pin.IRQ_RISING,
        handler=callback,
    )


def read_encoder_ticks():

    irq_state = machine.disable_irq()

    values = [
        encoder_ticks[0],
        encoder_ticks[1],
        encoder_ticks[2],
        encoder_ticks[3],
    ]

    machine.enable_irq(
        irq_state
    )

    return values


def reset_encoder_ticks():

    irq_state = machine.disable_irq()

    for i in range(4):

        encoder_ticks[i] = 0

    machine.enable_irq(
        irq_state
    )


# ============================================================
# IBUS UART
# ============================================================

ibus = UART(
    IBUS_UART_ID,
    baudrate=IBUS_BAUD,
    tx=Pin(IBUS_TX_PIN),
    rx=Pin(IBUS_RX_PIN),
)

ibus_buffer = bytearray()

rc_channels = [
    1500
    for _ in range(14)
]

last_rc_ms = None


# ============================================================
# IBUS PARSER
#
# IMPORTANT:
# Uses slicing instead of "del bytearray[...]"
# because MicroPython Pico does not support item deletion.
# ============================================================

def parse_ibus():

    global rc_channels
    global last_rc_ms
    global ibus_buffer

    available = ibus.any()

    if available:

        data = ibus.read(
            available
        )

        if data:

            ibus_buffer.extend(
                data
            )

    # Prevent corrupted data from making buffer huge.
    if len(ibus_buffer) > 512:

        ibus_buffer = (
            ibus_buffer[-128:]
        )

    while len(ibus_buffer) >= 32:

        # ----------------------------------------------------
        # FIND HEADER
        # ----------------------------------------------------

        if (
            ibus_buffer[0] != 0x20
            or
            ibus_buffer[1] != 0x40
        ):

            ibus_buffer = (
                ibus_buffer[1:]
            )

            continue

        # ----------------------------------------------------
        # GET PACKET
        # ----------------------------------------------------

        packet = (
            ibus_buffer[:32]
        )

        received_checksum = (
            packet[30]
            |
            (packet[31] << 8)
        )

        calculated_checksum = (
            0xFFFF
            -
            (
                sum(packet[:30])
                & 0xFFFF
            )
        ) & 0xFFFF

        # ----------------------------------------------------
        # BAD CHECKSUM
        # ----------------------------------------------------

        if (
            received_checksum
            != calculated_checksum
        ):

            ibus_buffer = (
                ibus_buffer[1:]
            )

            continue

        # ----------------------------------------------------
        # VALID PACKET
        # ----------------------------------------------------

        ibus_buffer = (
            ibus_buffer[32:]
        )

        channels = []

        for i in range(14):

            offset = (
                2
                + i * 2
            )

            value = (
                packet[offset]
                |
                (
                    packet[
                        offset + 1
                    ]
                    << 8
                )
            )

            channels.append(
                value
            )

        rc_channels = channels

        last_rc_ms = (
            time.ticks_ms()
        )


# ============================================================
# RC NORMALIZATION
# ============================================================

def normalize_rc(value):

    diff = (
        value
        - RC_CENTER
    )

    if (
        abs(diff)
        <= RC_DEADBAND
    ):

        return 0.0

    if diff > 0:

        normalized = (
            diff
            /
            (
                RC_MAX
                - RC_CENTER
            )
        )

    else:

        normalized = (
            diff
            /
            (
                RC_CENTER
                - RC_MIN
            )
        )

    return clamp(
        normalized,
        -1.0,
        1.0,
    )


# ============================================================
# CH9 CONTROL MODE
# ============================================================

def get_control_mode():

    now = time.ticks_ms()

    # --------------------------------------------------------
    # NO REMOTE SIGNAL
    # --------------------------------------------------------

    if last_rc_ms is None:

        return "FAILSAFE"

    if (
        time.ticks_diff(
            now,
            last_rc_ms,
        )
        > RC_TIMEOUT_MS
    ):

        return "FAILSAFE"

    # --------------------------------------------------------
    # CH9
    # --------------------------------------------------------

    mode_value = (
        rc_channels[
            MODE_CHANNEL
        ]
    )

    # LOW -> AUTO

    if (
        mode_value
        <= MODE_AUTO_MAX
    ):

        return "AUTO"

    # HIGH -> MANUAL

    if (
        mode_value
        >= MODE_MANUAL_MIN
    ):

        return "MANUAL"

    # MIDDLE -> IDLE

    return "IDLE"


# ============================================================
# MECANUM MIX
# ============================================================

def mecanum_mix(
    forward,
    strafe,
    rotate,
):

    fl = (
        forward
        - strafe
        - rotate
    )

    fr = (
        forward
        + strafe
        + rotate
    )

    rl = (
        forward
        + strafe
        - rotate
    )

    rr = (
        forward
        - strafe
        + rotate
    )

    peak = max(
        abs(fl),
        abs(fr),
        abs(rl),
        abs(rr),
        1.0,
    )

    fl /= peak
    fr /= peak
    rl /= peak
    rr /= peak

    return [
        int(fl * MAX_COMMAND),
        int(fr * MAX_COMMAND),
        int(rl * MAX_COMMAND),
        int(rr * MAX_COMMAND),
    ]


# ============================================================
# MANUAL FLYSKY CONTROL
# ============================================================

def get_manual_commands():

    ch1 = (
        rc_channels[0]
    )

    ch2 = (
        rc_channels[1]
    )

    ch4 = (
        rc_channels[3]
    )

    strafe = (
        normalize_rc(ch1)
        * STRAFE_SIGN
    )

    forward = (
        normalize_rc(ch2)
        * FORWARD_SIGN
    )

    rotate = (
        normalize_rc(ch4)
        * ROTATE_SIGN
    )

    return mecanum_mix(
        forward,
        strafe,
        rotate,
    )


# ============================================================
# ROS AUTO COMMAND
# ============================================================

auto_motor_command = [
    0,
    0,
    0,
    0,
]

last_auto_command_ms = None


# ============================================================
# USB SERIAL FROM RPI
# ============================================================

usb_poll = uselect.poll()

usb_poll.register(
    sys.stdin,
    uselect.POLLIN,
)


def process_usb_line(line):

    global auto_motor_command
    global last_auto_command_ms

    line = line.strip()

    if not line:
        return

    parts = (
        line.split()
    )

    command = (
        parts[0].upper()
    )

    # ========================================================
    # MOTOR FL FR RL RR
    # ========================================================

    if (
        command == "MOTOR"
        and len(parts) == 5
    ):

        try:

            values = [
                int(parts[1]),
                int(parts[2]),
                int(parts[3]),
                int(parts[4]),
            ]

        except ValueError:

            return

        auto_motor_command = [
            int(
                clamp(
                    value,
                    -MAX_COMMAND,
                    MAX_COMMAND,
                )
            )
            for value in values
        ]

        last_auto_command_ms = (
            time.ticks_ms()
        )

        return

    # ========================================================
    # AUTO STOP
    # ========================================================

    if command == "STOP":

        auto_motor_command = [
            0,
            0,
            0,
            0,
        ]

        last_auto_command_ms = (
            time.ticks_ms()
        )

        return

    # ========================================================
    # PING
    # ========================================================

    if command == "PING":

        print(
            "PONG"
        )

        return

    # ========================================================
    # ENCODER QUERY
    # ========================================================

    if command == "ENC?":

        ticks = (
            read_encoder_ticks()
        )

        print(
            "ENC",
            ticks[0],
            ticks[1],
            ticks[2],
            ticks[3],
        )

        return

    # ========================================================
    # ENCODER RESET
    # ========================================================

    if command == "ENC_RESET":

        reset_encoder_ticks()

        print(
            "ENC_RESET_OK"
        )

        return


def read_usb():

    while (
        usb_poll.poll(0)
    ):

        try:

            line = (
                sys.stdin.readline()
            )

        except Exception:

            return

        if not line:

            return

        process_usb_line(
            line
        )


# ============================================================
# STARTUP
# ============================================================

stop_all()

print(
    "PICO_AUTO_MANUAL_READY"
)

last_encoder_report = (
    time.ticks_ms()
)

last_status_report = (
    time.ticks_ms()
)

previous_mode = None


# ============================================================
# MAIN LOOP
# ============================================================

while True:

    now = (
        time.ticks_ms()
    )

    # --------------------------------------------------------
    # READ INPUTS
    # --------------------------------------------------------

    parse_ibus()
    read_usb()

    # --------------------------------------------------------
    # GET CH9 MODE
    # --------------------------------------------------------

    mode = (
        get_control_mode()
    )

    # ========================================================
    # MODE CHANGE
    # ========================================================

    if (
        mode
        != previous_mode
    ):

        # Zero output immediately whenever authority changes.
        stop_all()

        previous_mode = mode

        print(
            "MODE",
            mode,
        )

    # ========================================================
    # AUTO MODE
    # ========================================================

    if mode == "AUTO":

        # Only Raspberry Pi / ROS controls motors.

        if (
            last_auto_command_ms
            is None
        ):

            stop_all()

        elif (
            time.ticks_diff(
                now,
                last_auto_command_ms,
            )
            > AUTO_TIMEOUT_MS
        ):

            # ROS stopped sending commands.
            stop_all()

        else:

            set_all_motors(
                auto_motor_command
            )

    # ========================================================
    # IDLE MODE
    # ========================================================

    elif mode == "IDLE":

        # Remote ignored.
        # ROS ignored.
        # Motors always stopped.

        stop_all()

    # ========================================================
    # MANUAL MODE
    # ========================================================

    elif mode == "MANUAL":

        # FlySky talks directly to Pico.

        manual_commands = (
            get_manual_commands()
        )

        set_all_motors(
            manual_commands
        )

    # ========================================================
    # FAILSAFE
    # ========================================================

    else:

        stop_all()

    # ========================================================
    # ENCODER -> RPI
    # ========================================================

    if (
        time.ticks_diff(
            now,
            last_encoder_report,
        )
        >= ENC_REPORT_MS
    ):

        last_encoder_report = (
            now
        )

        ticks = (
            read_encoder_ticks()
        )

        print(
            "ENC",
            ticks[0],
            ticks[1],
            ticks[2],
            ticks[3],
        )

    # ========================================================
    # STATUS -> RPI
    # ========================================================

    if (
        time.ticks_diff(
            now,
            last_status_report,
        )
        >= STATUS_REPORT_MS
    ):

        last_status_report = (
            now
        )

        print(
            "MODE",
            mode,
        )

        # All 14 channels.
        print(
            "RC",
            rc_channels[0],
            rc_channels[1],
            rc_channels[2],
            rc_channels[3],
            rc_channels[4],
            rc_channels[5],
            rc_channels[6],
            rc_channels[7],
            rc_channels[8],
            rc_channels[9],
            rc_channels[10],
            rc_channels[11],
            rc_channels[12],
            rc_channels[13],
        )

    time.sleep_ms(
        5
    )
