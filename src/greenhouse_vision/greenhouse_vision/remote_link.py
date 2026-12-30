"""Lets a PC run person detection for the robot (station app). Standard library only.

The PC fetches frames ({"after": seq}) and posts boxes ({"seq", "boxes", "infer_ms", "frame": false}) on
separate requests, so the next frame travels while it is still detecting on the current one. Freshness is judged
by the Pi's own capture time of that frame, so the two clocks never need to agree. When results stop or
arrive late, `poll()` returns None and the node goes back to detecting on the Pi.
"""

import hmac
import json
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8767
MAX_AGE_S = 0.25  # follower treats a detection as gone 0.5 s after it arrives
MAX_BOXES = 50


class RemoteLink:

    def __init__(self, token, latest_frame, encode, max_age_s=MAX_AGE_S, clock=time.perf_counter, status=dict, reset=lambda: None,
                 map_reply=lambda have_seq: None):
        """latest_frame() -> (sequence, capture_time, image) or None; encode(image) -> JPEG bytes."""
        self.token = token
        self.latest_frame = latest_frame
        self.encode = encode
        self.max_age_s = max_age_s
        self.clock = clock
        self.status = status  # () -> dict of follower values, shown on the PC
        self.reset = reset  # () -> forget the followed person
        self.map_reply = map_reply  # (sequence the PC has) -> (meta, compressed cells) or None
        self.lock = threading.Lock()
        self.sent = {}  # sequence -> (capture_time, image) of frames handed to the PC
        self.result = None
        self.server = None

    def next_frame(self, after=None, wait_s=0.2):
        """Newest frame as (sequence, jpeg). Waits for one newer than `after`, so the PC runs at camera rate."""
        deadline = time.monotonic() + wait_s
        latest = self.latest_frame()
        while latest is not None and latest[0] == after and time.monotonic() < deadline:
            time.sleep(0.005)
            latest = self.latest_frame()
        if latest is None or self.clock() - latest[1] > self.max_age_s:
            return None
        sequence, captured, image = latest
        with self.lock:
            self.sent[sequence] = (captured, image)
            while len(self.sent) > 30:
                del self.sent[next(iter(self.sent))]
        return sequence, self.encode(image)

    def submit(self, data):
        """Store boxes [[x1, y1, x2, y2, confidence], ...]. Raises ValueError on malformed input."""
        try:
            sequence = int(data["seq"])
            boxes = [[float(v) for v in box] for box in data["boxes"][:MAX_BOXES]]
            infer_ms = float(data["infer_ms"])
        except (KeyError, TypeError, OverflowError) as error:
            raise ValueError("malformed result") from error
        if any(len(b) != 5 or not all(map(math.isfinite, b)) for b in boxes) or not math.isfinite(infer_ms):
            raise ValueError("malformed result")
        with self.lock:
            frame = self.sent.get(sequence)
            if frame and (self.result is None or sequence > self.result["seq"]):
                self.result = {"seq": sequence, "boxes": boxes, "infer_ms": infer_ms, "captured": frame[0],
                               "image": frame[1], "used": False}

    def poll(self):
        """None: detect locally. False: PC is current, nothing new. dict: a new PC result to publish."""
        with self.lock:
            result = self.result
            if result is None or self.clock() - result["captured"] > self.max_age_s:
                return None
            if result["used"]:
                return False
            result["used"] = True
            return result

    def start(self, port=PORT):
        link = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 5

            def do_POST(self):
                if not hmac.compare_digest(self.headers.get("X-Token", "").encode(), link.token.encode()):
                    return self.send_error(401)
                if self.path not in ("/api/detect", "/api/map"):
                    return self.send_error(404)
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if not 0 <= length <= 10000:
                        raise ValueError
                    data = json.loads(self.rfile.read(length) or "{}")
                    if self.path == "/api/map":
                        return self.send_map(data.get("seq"))
                    if "boxes" in data:
                        link.submit(data)
                    after = data.get("after")
                    if data.get("reset") is True:
                        link.reset()
                except (ValueError, TypeError, AttributeError):
                    return self.send_error(400)
                if data.get("frame") is False:
                    self.send_response(204)
                    return self.end_headers()
                frame = link.next_frame(after)
                if frame is None:
                    return self.send_error(503)
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(frame[1])))
                self.send_header("X-Seq", str(frame[0]))
                self.send_header("X-Follow", json.dumps(link.status()))
                self.end_headers()
                self.wfile.write(frame[1])

            def send_map(self, have_seq):
                reply = link.map_reply(have_seq)
                if reply is None:
                    return self.send_error(503)
                meta, cells = reply
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(cells)))
                self.send_header("X-Map", json.dumps(meta))
                self.end_headers()
                self.wfile.write(cells)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, name="remote-link", daemon=True).start()
        return self.server.server_port

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
