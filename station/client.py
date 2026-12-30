"""Calls to the robot's network service (pi_agent.py). Standard library only."""
import functools
import json
import os
import queue
import re
import socket
import threading
import urllib.error
import urllib.request
import zlib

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


def fetch_map(host, token, have_seq):
    """(meta, cells or None when have_seq is current), or None while the robot has no map."""
    check(host, token)
    try:
        request = urllib.request.Request(
            f"http://{address(host)}:{DETECT_PORT}/api/map", headers={"X-Token": token},
            data=json.dumps({"seq": have_seq}).encode())
        with opener.open(request, timeout=5) as reply:
            meta, packed = json.loads(reply.headers["X-Map"]), reply.read()
        cells = zlib.decompress(packed) if packed else None
        if cells is not None and len(cells) != meta["w"] * meta["h"]:
            return None
        return meta, cells
    except (OSError, ValueError, KeyError, TypeError, zlib.error):  # HTTPError is an OSError
        return None


def map_name_ok(name):
    return bool(name.strip(". ")) and len(name) <= 64 and not re.search(r'[\\/:*?"<>|#\x00-\x1f]', name)


def load_map(path):
    """(meta, cells) from a map_server .yaml + .pgm pair, the reverse of save_map."""
    with open(path, encoding="utf-8") as source:
        fields = dict(line.split(":", 1) for line in source.read().splitlines() if ":" in line)
    res, occupied, free = (float(fields[k]) for k in ("resolution", "occupied_thresh", "free_thresh"))
    ox, oy = json.loads(fields["origin"].strip())[:2]
    with open(os.path.join(os.path.dirname(path), fields["image"].strip()), "rb") as source:
        data = source.read()
    header = re.match(rb"P5\s+(?:#[^\n]*\n\s*)*(\d+)\s+(\d+)\s+255\s", data)
    if not header:
        raise ValueError("not an 8-bit PGM map")
    width, height = int(header[1]), int(header[2])
    pixels = data[header.end():]
    if width < 1 or height < 1 or len(pixels) != width * height:
        raise ValueError("map image does not match its size")

    def cell(shade):
        probability = (255 - shade) / 255
        return 100 if probability > occupied else 0 if probability < free and shade != 205 else 255

    table = bytes(cell(v) for v in range(256))
    cells = b"".join(pixels[r * width:(r + 1) * width] for r in range(height - 1, -1, -1)).translate(table)
    return {"w": width, "h": height, "res": res, "ox": ox, "oy": oy, "pose": None}, cells


def save_map(folder, name, meta, cells):
    """map_server format (.pgm + .yaml), so Nav2 can load it later. Returns the .yaml path."""
    os.makedirs(folder, exist_ok=True)
    width, height = meta["w"], meta["h"]
    shade = bytes(0 if 65 <= v <= 100 else 254 if v <= 25 else 205 for v in range(256))
    with open(os.path.join(folder, name + ".pgm"), "wb") as out:
        out.write(f"P5\n{width} {height}\n255\n".encode())
        for row in range(height - 1, -1, -1):  # the image starts at the top, the map at the bottom
            out.write(cells[row * width:(row + 1) * width].translate(shade))
    path = os.path.join(folder, name + ".yaml")
    with open(path, "w", encoding="utf-8") as out:
        out.write(f"image: {name}.pgm\nresolution: {meta['res']}\norigin: [{meta['ox']}, {meta['oy']}, 0.0]\n"
                  "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n")
    return path


def run_detection(host, token, detect, on_frame, on_error, stop, reset=None, on_sent=None):
    """Detect on this PC until `stop` is set. detect(jpeg) -> (boxes, infer_ms).
    on_error("camera" | "result", message) keeps the two directions apart; on_sent() follows each delivered result."""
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
                on_error("camera", str(e))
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
            on_error("result", str(e))
        else:
            if on_sent:
                on_sent()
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
