"""Calls to the robot's network service (pi_agent.py). Standard library only."""
import functools
import json
import queue
import re
import socket
import threading
import urllib.error
import urllib.request

PORT = 8765
DETECT_PORT = 8767
# The robot is on the local network: never send the pairing code through a system proxy.
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def check(host, token):
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        raise RuntimeError("ใส่ชื่อหรือ IP ของหุ่นให้ถูกต้อง")
    if not token.isascii() or not token.isalnum():
        raise RuntimeError("รหัสจับคู่เป็นตัวอักษรอังกฤษหรือตัวเลขเท่านั้น")


@functools.lru_cache(maxsize=8)
def address(host):
    """IPv4 of the robot. By name, Windows tries its IPv6 address first and loses 2 s on every request
    (the robot listens on IPv4 only)."""
    return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]


def call(host, token, path, body=None):
    check(host, token)
    try:
        request = urllib.request.Request(
            f"http://{address(host)}:{PORT}{path}", headers={"X-Token": token},
            data=None if body is None else json.dumps(body).encode())
        with opener.open(request, timeout=20) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise RuntimeError("รหัสจับคู่ไม่ถูกต้อง") from None
        try:
            message = json.load(e)["error"]
        except (ValueError, KeyError):
            message = f"หุ่นตอบกลับผิดพลาด ({e.code})"
        raise RuntimeError(message) from None
    except (OSError, ValueError):
        address.cache_clear()  # the robot may have a new address
        raise RuntimeError("ติดต่อหุ่นไม่ได้ ตรวจว่าเปิดเครื่องและอยู่เครือข่ายเดียวกัน") from None


def exchange(host, token, body):
    """One request to the robot's detector: (sequence, jpeg, follow), or None when no frame was asked for."""
    try:
        request = urllib.request.Request(
            f"http://{address(host)}:{DETECT_PORT}/api/detect", headers={"X-Token": token},
            data=json.dumps(body).encode())
        with opener.open(request, timeout=2) as reply:
            if reply.status == 204:
                return None
            follow = json.loads(reply.headers.get("X-Follow") or "{}")
            return int(reply.headers["X-Seq"]), reply.read(), follow
    except urllib.error.HTTPError as e:
        raise RuntimeError("รหัสจับคู่ไม่ถูกต้อง" if e.code == 401 else
                           "กล้องบนหุ่นยังไม่มีภาพ" if e.code == 503 else f"หุ่นตอบกลับผิดพลาด ({e.code})") from None
    except (OSError, ValueError):
        address.cache_clear()
        raise RuntimeError("ติดต่อตัวตรวจจับไม่ได้ ตรวจว่าโปรแกรมตรวจจับคนบน Pi ทำงานอยู่") from None


def run_detection(host, token, detect, on_frame, on_error, stop, reset=None):
    """Detect on this PC until `stop` is set. detect(jpeg) -> (boxes, infer_ms)."""
    check(host, token)
    newest = queue.Queue(maxsize=1)

    def fetch():  # runs beside the detection, so transfer time does not lower the frame rate
        last = None
        while not stop.is_set():
            body = {"after": last}
            if reset is not None and reset.is_set():
                reset.clear()
                body["reset"] = True
            try:
                last, jpeg, follow = exchange(host, token, body)
            except RuntimeError as e:
                on_error(str(e))
                stop.wait(1.0)
                continue
            try:
                newest.get_nowait()  # drop a frame the detector never got to
            except queue.Empty:
                pass
            newest.put((last, jpeg, follow))

    fetcher = threading.Thread(target=fetch, daemon=True)
    fetcher.start()
    previous = None
    while not stop.is_set():
        try:
            sequence, jpeg, follow = newest.get(timeout=0.1)
        except queue.Empty:
            continue
        if sequence == previous:
            continue
        previous = sequence
        boxes, infer_ms = detect(jpeg)
        try:
            exchange(host, token, {"seq": sequence, "boxes": boxes, "infer_ms": infer_ms, "frame": False})
        except RuntimeError as e:
            on_error(str(e))
        on_frame(jpeg, boxes, infer_ms, follow)
    fetcher.join(timeout=3)


class Changes:
    """For the event log: report a value once it has held for `hold_s` and differs from the last report."""

    def __init__(self, hold_s=0.5):
        self.hold_s = hold_s
        self.pending, self.reported = {}, {}

    def update(self, key, value, now):
        if value != self.pending.get(key, (None, 0))[0]:
            self.pending[key] = (value, now)
        if value is None or value == self.reported.get(key) or now - self.pending[key][1] < self.hold_s:
            return False
        self.reported[key] = value
        return True


def describe_command(vx, vy, wz):
    """Robot frame: +x forward, +y left, +z turns left."""
    parts = [name for value, name in (
        (vx, "เดินหน้า"), (-vx, "ถอยหลัง"), (vy, "สไลด์ซ้าย"), (-vy, "สไลด์ขวา"),
        (wz, "เลี้ยวซ้าย"), (-wz, "เลี้ยวขวา")) if value > 0.01]
    return " + ".join(parts) or "หยุด"
