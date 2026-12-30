from types import SimpleNamespace

import pytest

from greenhouse_vision import camera_stream, devices


def add_video(root, name, index, parent):
    real = root / "devices" / parent
    real.mkdir(parents=True, exist_ok=True)
    node = root / "class" / name
    node.mkdir(parents=True)
    (node / "index").write_text(f"{index}\n")
    (node / "device").symlink_to(real)


def test_camera_is_the_usb_image_stream_not_a_pi_isp_node(tmp_path):
    add_video(tmp_path, "video19", 0, "platform/axi/1000800000.codec")
    add_video(tmp_path, "video24", 4, "platform/axi/1000880000.pisp_be")
    with pytest.raises(RuntimeError, match="No USB camera"):
        devices.find_camera(tmp_path / "class")
    add_video(tmp_path, "video9", 1, "platform/axi/usb4/4-1/4-1:1.0")     # metadata node
    add_video(tmp_path, "video10", 0, "platform/axi/usb4/4-1/4-1:1.0")
    add_video(tmp_path, "video38", 0, "platform/axi/usb2/2-1/2-1:1.0")
    assert devices.find_camera(tmp_path / "class") == "/dev/video10"


def port(device, vid=0x10C4, pid=0xEA60):
    return SimpleNamespace(device=device, vid=vid, pid=pid)


def test_lidar_is_found_by_usb_id_and_never_guessed(monkeypatch):
    pico = port("/dev/ttyACM0", 0x2E8A, 0x0005)
    ports = [pico, port("/dev/ttyAMA10", None, None)]
    monkeypatch.setattr(devices.list_ports, "comports", lambda: ports)
    with pytest.raises(RuntimeError, match="No RPLIDAR"):
        devices.find_lidar()
    ports.append(port("/dev/ttyUSB3"))
    assert devices.find_lidar() == "/dev/ttyUSB3"
    ports.append(port("/dev/ttyUSB0"))
    with pytest.raises(RuntimeError, match="Several"):
        devices.find_lidar()


def test_camera_is_searched_again_on_every_open(monkeypatch):
    """Replugged into another port while running: the recovery must open the new device."""
    found = iter(["/dev/video0", "/dev/video7"])
    opened = []

    def capture(source, backend):
        opened.append(source)
        return SimpleNamespace(isOpened=lambda: True)

    monkeypatch.setattr(camera_stream, "find_camera", lambda: next(found))
    monkeypatch.setattr(camera_stream.cv2, "VideoCapture", capture)
    monkeypatch.setattr(camera_stream.LatestFrameCamera, "_disable_dynamic_framerate", lambda self: None)
    camera = camera_stream.LatestFrameCamera(device="auto")
    camera._open()
    camera._open()
    assert camera.device == "/dev/video7"
    assert "device=/dev/video0 " in opened[0] and "device=/dev/video7 " in opened[1]


def test_explicit_camera_device_is_kept(monkeypatch):
    monkeypatch.setattr(camera_stream.cv2, "VideoCapture", lambda *a: SimpleNamespace(isOpened=lambda: True))
    monkeypatch.setattr(camera_stream.LatestFrameCamera, "_disable_dynamic_framerate", lambda self: None)
    camera = camera_stream.LatestFrameCamera(device="/dev/video5")
    camera._open()
    assert camera.device == "/dev/video5"


def test_full_frame_rate_restores_the_previous_setting():
    from greenhouse_vision.camera_stream import LatestFrameCamera

    camera, state = LatestFrameCamera("/dev/null"), [1]

    def control(value=None):
        if value is None:
            return state[0]
        state[0] = value

    camera._control = control
    camera.set_full_frame_rate(False)
    assert state == [1]
    camera.set_full_frame_rate(True)
    camera.set_full_frame_rate(True)
    assert state == [0]
    camera.set_full_frame_rate(False)
    assert state == [1]
