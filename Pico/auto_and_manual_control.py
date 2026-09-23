from machine import Pin, PWM, UART
import machine
import sys
import time
import uselect


# ============================================================
# MOTOR CONFIG
# ============================================================

# BTS7960
#
# FL : RPWM GP2 / LPWM GP3
# FR : RPWM GP4 / LPWM GP5
# RL : RPWM GP6 / LPWM GP7
# RR : RPWM GP8 / LPWM GP9

MOTOR_PINS = [
    (2, 3),    # FL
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

# FL A/B = GP10 / GP11
# FR A/B = GP12 / GP13
# RL A/B = GP14 / GP15
# RR A/B = GP16 / GP17

ENCODER_PINS = [
    (10, 11),   # FL
    (12, 13),   # FR
    (14, 15),   # RL
    (16, 17),   # RR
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

# FlySky Receiver iBUS signal -> GP1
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

# iBUS index starts from 0
#
# CH1 = index 0
# CH2 = index 1
# CH3 = index 2
# CH4 = index 3
# ...
# CH9 = index 8

CH_STRAFE = 0       # CH1
CH_FORWARD = 1      # CH2
CH_THROTTLE = 2     # CH3 - unused
CH_ROTATE = 3       # CH4

MODE_CHANNEL = 8    # CH9


# ============================================================
# MANUAL CONTROL DIRECTION
# ============================================================

# Based on actual testing:
#
# CH1 was reversed
# CH2 direction correct
# CH4 was reversed

STRAFE_SIGN = -1
FORWARD_SIGN = 1
ROTATE_SIGN = -1


# ============================================================
# GENERAL RC CALIBRATION
# ============================================================

RC_MIN = 1000
RC_CENTER = 1500
RC_MAX = 2000

# Used for CH1 / CH4
RC_DEADBAND = 25


# ============================================================
# CH2 CUSTOM NEUTRAL RANGE
# ============================================================

# Actual behavior requested:
#
# CH2 < 1490
#     BACKWARD
#
# CH2 1490 - 1600
#     STOP
#
# CH2 > 1600
#     FORWARD

CH2_NEUTRAL_LOW = 1490
CH2_NEUTRAL_HIGH = 1600


# ============================================================
# CH9 MODE SELECTOR
# ============================================================

# CH9 LOW
# <= 1300
# MANUAL
#
# CH9 CENTER
# 1300 - 1700
# IDLE
#
# CH9 HIGH
# >= 1700
# AUTO

MODE_MANUAL_MAX = 1300
MODE_AUTO_MIN = 1700


# ============================================================
# FAILSAFES
# ============================================================

# FlySky signal lost
RC_TIMEOUT_MS = 500

# ROS / Raspberry Pi AUTO command lost
AUTO_TIMEOUT_MS = 500


# ============================================================
# REPORT RATE
# ============================================================

# Encoder to Raspberry Pi
ENC_REPORT_MS = 50       # 20 Hz

# MODE + RC channels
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

    rpwm.freq(
        PWM_FREQ
    )

    lpwm.freq(
        PWM_FREQ
    )

    rpwm.duty_u16(0)
    lpwm.duty_u16(0)

    motors.append(
        (rpwm, lpwm)
    )


# ============================================================
# UTILITY
# ============================================================

def clamp(
    value,
    minimum,
    maximum,
):

    if value < minimum:
        return minimum

    if value > maximum:
        return maximum

    return value


# ============================================================
# MOTOR CONTROL
# ============================================================

def set_motor(
    index,
    command,
):

    command = int(
        clamp(
            command,
            -MAX_COMMAND,
            MAX_COMMAND,
        )
    )

    command *= (
        MOTOR_DIR[index]
    )

    duty = int(
        abs(command)
        * 65535
        / MAX_COMMAND
    )

    rpwm, lpwm = (
        motors[index]
    )

    if command > 0:

        rpwm.duty_u16(
            duty
        )

        lpwm.duty_u16(
            0
        )

    elif command < 0:

        rpwm.duty_u16(
            0
        )

        lpwm.duty_u16(
            duty
        )

    else:

        rpwm.duty_u16(0)
        lpwm.duty_u16(0)


def set_all_motors(
    commands,
):

    for i in range(4):

        set_motor(
            i,
            commands[i],
        )


def stop_all():

    set_all_motors(
        [
            0,
            0,
            0,
            0,
        ]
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


def make_encoder_callback(
    index,
):

    def callback(pin):

        if encoder_b[index].value():

            encoder_ticks[index] += 1

        else:

            encoder_ticks[index] -= 1

    return callback


encoder_callbacks = []


for i in range(4):

    callback = (
        make_encoder_callback(i)
    )

    encoder_callbacks.append(
        callback
    )

    encoder_a[i].irq(
        trigger=Pin.IRQ_RISING,
        handler=callback,
    )


# ============================================================
# ENCODER FUNCTIONS
# ============================================================

def read_encoder_ticks():

    irq_state = (
        machine.disable_irq()
    )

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

    irq_state = (
        machine.disable_irq()
    )

    for i in range(4):

        encoder_ticks[i] = 0

    machine.enable_irq(
        irq_state
    )


# ============================================================
# IBUS UART INITIALIZATION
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
# ============================================================

def parse_ibus():

    global rc_channels
    global last_rc_ms
    global ibus_buffer

    available = (
        ibus.any()
    )

    if available:

        data = (
            ibus.read(
                available
            )
        )

        if data:

            ibus_buffer.extend(
                data
            )

    # Prevent corrupted stream from growing forever
    if (
        len(ibus_buffer)
        > 512
    ):

        ibus_buffer = (
            ibus_buffer[-128:]
        )

    while (
        len(ibus_buffer)
        >= 32
    ):

        # ====================================================
        # IBUS HEADER
        # ====================================================

        if (
            ibus_buffer[0]
            != 0x20
            or
            ibus_buffer[1]
            != 0x40
        ):

            # MicroPython-safe
            # No "del bytearray[...]"

            ibus_buffer = (
                ibus_buffer[1:]
            )

            continue

        # ====================================================
        # COPY PACKET
        # ====================================================

        packet = (
            ibus_buffer[:32]
        )

        # ====================================================
        # CHECKSUM
        # ====================================================

        received_checksum = (
            packet[30]
            |
            (
                packet[31]
                << 8
            )
        )

        calculated_checksum = (
            0xFFFF
            -
            (
                sum(
                    packet[:30]
                )
                & 0xFFFF
            )
        ) & 0xFFFF

        # ====================================================
        # BAD PACKET
        # ====================================================

        if (
            received_checksum
            != calculated_checksum
        ):

            ibus_buffer = (
                ibus_buffer[1:]
            )

            continue

        # ====================================================
        # VALID PACKET
        # ====================================================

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

        rc_channels = (
            channels
        )

        last_rc_ms = (
            time.ticks_ms()
        )


# ============================================================
# NORMAL RC INPUT
#
# Used for CH1 and CH4
# ============================================================

def normalize_rc(
    value,
):

    diff = (
        value
        - RC_CENTER
    )

    # --------------------------------------------------------
    # CENTER DEADZONE
    # --------------------------------------------------------

    if (
        abs(diff)
        <= RC_DEADBAND
    ):

        return 0.0

    # --------------------------------------------------------
    # POSITIVE
    # --------------------------------------------------------

    if diff > 0:

        normalized = (
            diff
            /
            (
                RC_MAX
                - RC_CENTER
            )
        )

    # --------------------------------------------------------
    # NEGATIVE
    # --------------------------------------------------------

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
# CH2 CUSTOM NORMALIZATION
# ============================================================

def normalize_forward(
    value,
):

    # ========================================================
    # STOP AREA
    #
    # 1490 <= CH2 <= 1600
    # ========================================================

    if (
        CH2_NEUTRAL_LOW
        <= value
        <= CH2_NEUTRAL_HIGH
    ):

        return 0.0

    # ========================================================
    # FORWARD
    #
    # > 1600
    # ========================================================

    if (
        value
        > CH2_NEUTRAL_HIGH
    ):

        normalized = (
            value
            - CH2_NEUTRAL_HIGH
        ) / (
            RC_MAX
            - CH2_NEUTRAL_HIGH
        )

        return clamp(
            normalized,
            0.0,
            1.0,
        )

    # ========================================================
    # BACKWARD
    #
    # < 1490
    # ========================================================

    normalized = -(
        CH2_NEUTRAL_LOW
        - value
    ) / (
        CH2_NEUTRAL_LOW
        - RC_MIN
    )

    return clamp(
        normalized,
        -1.0,
        0.0,
    )


# ============================================================
# CH9 CONTROL MODE
# ============================================================

def get_control_mode():

    now = (
        time.ticks_ms()
    )

    # ========================================================
    # NO RC SIGNAL
    # ========================================================

    if (
        last_rc_ms
        is None
    ):

        return "FAILSAFE"

    # ========================================================
    # RC TIMEOUT
    # ========================================================

    if (
        time.ticks_diff(
            now,
            last_rc_ms,
        )
        > RC_TIMEOUT_MS
    ):

        return "FAILSAFE"

    # ========================================================
    # READ CH9
    # ========================================================

    mode_value = (
        rc_channels[
            MODE_CHANNEL
        ]
    )

    # ========================================================
    # LOW -> MANUAL
    # ========================================================

    if (
        mode_value
        <= MODE_MANUAL_MAX
    ):

        return "MANUAL"

    # ========================================================
    # HIGH -> AUTO
    # ========================================================

    if (
        mode_value
        >= MODE_AUTO_MIN
    ):

        return "AUTO"

    # ========================================================
    # CENTER -> IDLE
    # ========================================================

    return "IDLE"


# ============================================================
# MECANUM MIXER
# ============================================================

def mecanum_mix(
    forward,
    strafe,
    rotate,
):

    # Robot convention:
    #
    # forward +  = forward
    # strafe +   = left
    # rotate +   = CCW / left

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

    # ========================================================
    # NORMALIZE MIX
    # ========================================================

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
        int(
            fl
            * MAX_COMMAND
        ),

        int(
            fr
            * MAX_COMMAND
        ),

        int(
            rl
            * MAX_COMMAND
        ),

        int(
            rr
            * MAX_COMMAND
        ),
    ]


# ============================================================
# MANUAL CONTROL
# ============================================================

def get_manual_commands():

    # ========================================================
    # CH1 = STRAFE
    # ========================================================

    strafe = (
        normalize_rc(
            rc_channels[
                CH_STRAFE
            ]
        )
        * STRAFE_SIGN
    )

    # ========================================================
    # CH2 = FORWARD / BACKWARD
    #
    # Uses special 1490-1600 neutral zone
    # ========================================================

    forward = (
        normalize_forward(
            rc_channels[
                CH_FORWARD
            ]
        )
        * FORWARD_SIGN
    )

    # ========================================================
    # CH4 = ROTATE
    # ========================================================

    rotate = (
        normalize_rc(
            rc_channels[
                CH_ROTATE
            ]
        )
        * ROTATE_SIGN
    )

    return mecanum_mix(
        forward,
        strafe,
        rotate,
    )


# ============================================================
# AUTO COMMAND STATE
# ============================================================

auto_motor_command = [
    0,
    0,
    0,
    0,
]

last_auto_command_ms = None


# ============================================================
# USB SERIAL FROM RASPBERRY PI
# ============================================================

usb_poll = (
    uselect.poll()
)

usb_poll.register(
    sys.stdin,
    uselect.POLLIN,
)


# ============================================================
# USB COMMAND PARSER
# ============================================================

def process_usb_line(
    line,
):

    global auto_motor_command
    global last_auto_command_ms

    line = (
        line.strip()
    )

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
        and
        len(parts) == 5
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
            for value
            in values
        ]

        last_auto_command_ms = (
            time.ticks_ms()
        )

        return

    # ========================================================
    # STOP
    # ========================================================

    if (
        command == "STOP"
    ):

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

    if (
        command == "PING"
    ):

        print(
            "PONG"
        )

        return

    # ========================================================
    # ENCODER QUERY
    # ========================================================

    if (
        command == "ENC?"
    ):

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

    if (
        command == "ENC_RESET"
    ):

        reset_encoder_ticks()

        print(
            "ENC_RESET_OK"
        )

        return


# ============================================================
# READ USB SERIAL
# ============================================================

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

print(
    "CH9 LOW=MANUAL CENTER=IDLE HIGH=AUTO"
)

print(
    "CH2 <1490=BACKWARD 1490-1600=STOP >1600=FORWARD"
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

    # ========================================================
    # READ INPUTS
    # ========================================================

    parse_ibus()

    read_usb()

    # ========================================================
    # READ CONTROL MODE
    # ========================================================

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

        # Always stop when changing authority
        stop_all()

        # If entering AUTO,
        # require a fresh ROS command.
        if (
            mode == "AUTO"
        ):

            auto_motor_command = [
                0,
                0,
                0,
                0,
            ]

            last_auto_command_ms = None

        previous_mode = (
            mode
        )

        print(
            "MODE",
            mode,
        )

    # ========================================================
    # MANUAL MODE
    # ========================================================

    if (
        mode == "MANUAL"
    ):

        manual_commands = (
            get_manual_commands()
        )

        set_all_motors(
            manual_commands
        )

    # ========================================================
    # IDLE MODE
    # ========================================================

    elif (
        mode == "IDLE"
    ):

        stop_all()

    # ========================================================
    # AUTO MODE
    # ========================================================

    elif (
        mode == "AUTO"
    ):

        # ----------------------------------------------------
        # No ROS command received
        # ----------------------------------------------------

        if (
            last_auto_command_ms
            is None
        ):

            stop_all()

        # ----------------------------------------------------
        # ROS command timeout
        # ----------------------------------------------------

        elif (
            time.ticks_diff(
                now,
                last_auto_command_ms,
            )
            > AUTO_TIMEOUT_MS
        ):

            stop_all()

        # ----------------------------------------------------
        # Valid fresh ROS command
        # ----------------------------------------------------

        else:

            set_all_motors(
                auto_motor_command
            )

    # ========================================================
    # FAILSAFE
    # ========================================================

    else:

        stop_all()

    # ========================================================
    # ENCODER REPORT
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
    # RC + MODE REPORT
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

        print(
            "RC",
            rc_channels[0],     # CH1
            rc_channels[1],     # CH2
            rc_channels[2],     # CH3
            rc_channels[3],     # CH4
            rc_channels[4],     # CH5
            rc_channels[5],     # CH6
            rc_channels[6],     # CH7
            rc_channels[7],     # CH8
            rc_channels[8],     # CH9
            rc_channels[9],     # CH10
            rc_channels[10],    # CH11
            rc_channels[11],    # CH12
            rc_channels[12],    # CH13
            rc_channels[13],    # CH14
        )

    # ========================================================
    # LOOP DELAY
    # ========================================================

    time.sleep_ms(
        5
    )
