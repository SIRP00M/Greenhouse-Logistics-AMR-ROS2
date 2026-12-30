"""Find the USB camera and the RPLIDAR by what they are, so they can be plugged into any port."""

import re
from pathlib import Path

from serial.tools import list_ports

AUTO = "auto"
LIDAR_USB_ID = (0x10C4, 0xEA60)  # Silicon Labs CP210x, the USB adapter of the RPLIDAR C1


def find_camera(sysfs="/sys/class/video4linux"):
    """
    Return the /dev/videoN of the first USB camera.

    A Pi 5 has many non-camera video nodes (codec, ISP), so only USB ones count; index 0 is the
    image stream (a webcam also exposes a metadata node).
    """
    nodes = sorted(Path(sysfs).glob("video*"), key=lambda n: int(re.sub(r"\D", "", n.name)))
    for node in nodes:
        try:
            is_stream = (node / "index").read_text().strip() == "0"
        except OSError:  # unplugged while we were looking
            continue
        if is_stream and "/usb" in (node / "device").resolve().as_posix():
            return f"/dev/{node.name}"
    raise RuntimeError("No USB camera found: check the cable and `lsusb`")


def find_lidar():
    """Return the serial port of the RPLIDAR. Never guesses between several candidates."""
    ports = sorted(p.device for p in list_ports.comports() if (p.vid, p.pid) == LIDAR_USB_ID)
    if len(ports) == 1:
        return ports[0]
    if not ports:
        raise RuntimeError("No RPLIDAR USB adapter found: check the cable and `lsusb`")
    raise RuntimeError(f"Several CP210x adapters found {ports}: choose one with lidar_port:=...")
