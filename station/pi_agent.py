"""Service on the Pi, independent of ROS: network setup, and opening camera + LiDAR (never the motors).

Standard library only.
"""
import hmac
import json
import os
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IFACE = "wlan0"
HOTSPOT = "amr-hotspot"
switch_lock = threading.Lock()
last_switch = {"state": "idle", "message": ""}
sensors_lock = threading.Lock()
sensors = None  # the `ros2 launch` this service started
last_seen = 0.0  # last request with the right pairing code
IDLE_S = 30  # the app pings every 5 s; silent this long means it was closed, crashed or lost the network
# Fixed command, nothing from the request: motors and odometry stay off.
SENSORS = ('. "$1/scripts/amr_env.sh" && exec ros2 launch greenhouse_vision greenhouse_amr.launch.py '
           'start_motor:=false odometry:=false')
MAPPING = ' mapping:=true handheld:=true'  # map with the LiDAR carried by hand, motors stay off


def run(*cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout.strip() if p.returncode == 0 else p.stderr.strip()


def fields(line, count):
    """Split one line of `nmcli -t` output, which escapes ':' and '\\'."""
    parts, cur, chars = [], "", iter(line)
    for c in chars:
        if c == "\\":
            cur += next(chars, "")
        elif c == ":" and len(parts) < count - 1:
            parts.append(cur)
            cur = ""
        else:
            cur += c
    return parts + [cur]


def active_connection():
    _, out = run("nmcli", "-t", "-f", "GENERAL.CONNECTION", "device", "show", IFACE)
    return fields(out, 2)[-1]


def status():
    _, ip = run("nmcli", "-g", "IP4.ADDRESS", "device", "show", IFACE)
    return {"connection": active_connection(), "address": ip.split("/")[0], "switch": dict(last_switch),
            "sensors": sensors_running()}


def scan():
    code, out = run("nmcli", "-t", "-f", "IN-USE,SIGNAL,SECURITY,SSID", "device", "wifi", "list", "--rescan", "yes")
    if code:
        raise RuntimeError(out)
    best = {}
    for line in out.splitlines():
        used, signal, security, ssid = fields(line, 4)
        if not ssid:
            continue
        # One entry per name (several access points share it): strongest signal, in use if any is.
        seen = best.get(ssid, {"signal": 0, "in_use": False})
        best[ssid] = {"ssid": ssid, "signal": max(int(signal), seen["signal"]),
                      "secure": bool(security), "in_use": used == "*" or seen["in_use"]}
    return sorted(best.values(), key=lambda n: -n["signal"])


def check_wifi(ssid, password):
    if not isinstance(ssid, str) or not isinstance(password, str):
        raise ValueError("ssid and password must be text")
    if not 1 <= len(ssid.encode()) <= 32 or ssid.startswith("-"):
        raise ValueError("invalid network name")
    if password and not 8 <= len(password) <= 63:
        raise ValueError("password must be 8-63 characters")


def switch(target, password=""):
    """Join `target` (or the hotspot profile). On failure restore the previous connection."""
    previous = active_connection()
    if target == HOTSPOT:
        code, out = run("nmcli", "--wait", "30", "connection", "up", HOTSPOT)
    else:
        known = run("nmcli", "-g", "connection.id", "connection", "show", target)[0] == 0
        # shortcut: the password is visible in the Pi's process list; fine on a single-user robot.
        secret = ("password", password) if password else ()
        code, out = run("nmcli", "--wait", "30", "device", "wifi", "connect", target, *secret, "ifname", IFACE)
        if code and not known:
            run("nmcli", "connection", "delete", "id", target)
    if code and previous:
        run("nmcli", "--wait", "30", "connection", "up", previous)
    return code == 0, out


def switch_in_background(target, password):
    try:
        ok, out = switch(target, password)
        last_switch.update(state="ok" if ok else "failed", message="" if ok else out)
    except Exception as e:
        last_switch.update(state="failed", message=str(e))
    finally:
        switch_lock.release()


def robot_running():
    # shortcut: only sees the systemd service, not a manual `ros2 launch`; use the mode switch once it exists.
    return run("systemctl", "is-active", "amr")[0] == 0


def sensors_running():
    return sensors is not None and sensors.poll() is None


def stop_sensors():
    os.killpg(sensors.pid, signal.SIGINT)
    try:
        sensors.wait(12)
    except subprocess.TimeoutExpired:
        os.killpg(sensors.pid, signal.SIGKILL)


def set_sensors(on, mapping=False):
    """Start or stop camera + LiDAR + detection. Raises RuntimeError when the robot is already in use.
    mapping restarts them with SLAM, so the map begins empty."""
    global sensors
    with sensors_lock:
        if on and mapping and sensors_running():
            stop_sensors()
            sensors = None
        if on and not sensors_running():
            # A motor bridge started by hand would obey the follower's commands, so refuse next to it.
            if robot_running() or run("pgrep", "-f", "[g]reenhouse_amr.launch|[s]erial_bridge")[0] == 0:
                raise RuntimeError("the robot software is already running; stop it first")
            repo = os.environ.get("AMR_REPO") or os.path.expanduser("~/Greenhouse-Logistics-AMR-ROS2")
            if not os.path.isfile(os.path.join(repo, "scripts/amr_env.sh")):
                raise RuntimeError("project folder not found on the robot: " + repo)
            with open(os.path.expanduser("~/amr_sensors.log"), "wb") as log:
                sensors = subprocess.Popen(
                    ["bash", "-c", SENSORS + (MAPPING if mapping else ""), "bash", repo], stdout=log, stderr=subprocess.STDOUT,
                    env=dict(os.environ, ROS_LOCALHOST_ONLY="1"), start_new_session=True)
        elif not on and sensors_running():
            stop_sensors()
    return {"sensors": sensors_running()}


def stop_if_abandoned():
    if sensors_running() and time.monotonic() - last_seen > IDLE_S:
        set_sensors(False)


def watchdog():
    while True:
        time.sleep(5)
        stop_if_abandoned()


class Handler(BaseHTTPRequestHandler):
    token = ""

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        global last_seen
        if hmac.compare_digest(self.headers.get("X-Token", "").encode(), self.token.encode()):
            last_seen = time.monotonic()
            return True
        self.reply(401, {"error": "wrong pairing code"})
        return False

    def do_GET(self):
        if not self.authorized():
            return
        handler = {"/api/status": status, "/api/wifi": scan,
                   "/api/ping": lambda: {"sensors": sensors_running()}}.get(self.path)
        if not handler:
            return self.reply(404, {"error": "not found"})
        try:
            self.reply(200, handler())
        except Exception as e:
            self.reply(500, {"error": str(e)})

    def do_POST(self):
        if not self.authorized():
            return
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1000)) or "{}")
            if self.path == "/api/sensors":
                on, mapping = body.get("on"), body.get("mapping", False)
                if not isinstance(on, bool) or not isinstance(mapping, bool):
                    raise ValueError("on and mapping must be true or false")
                try:
                    return self.reply(200, set_sensors(on, mapping))
                except (RuntimeError, OSError) as e:
                    return self.reply(409, {"error": str(e)})
            if self.path == "/api/wifi":
                target, password = body.get("ssid"), body.get("password", "")
                check_wifi(target, password)
            elif self.path == "/api/hotspot":
                target, password = HOTSPOT, ""
            else:
                return self.reply(404, {"error": "not found"})
        except (ValueError, AttributeError) as e:
            return self.reply(400, {"error": str(e)})
        if robot_running():
            return self.reply(409, {"error": "stop the robot (amr service) before changing network"})
        if not switch_lock.acquire(blocking=False):
            return self.reply(409, {"error": "a network change is already running"})
        last_switch.update(state="running", message="")
        # Answer first: the switch may cut the connection this request came in on.
        self.reply(202, {"ok": True})
        threading.Timer(1.0, switch_in_background, (target, password)).start()


def main():
    Handler.token = os.environ.get("AMR_TOKEN", "")
    if len(Handler.token) < 8:
        raise SystemExit("set AMR_TOKEN to a pairing code of at least 8 characters")
    threading.Thread(target=watchdog, daemon=True).start()
    # shortcut: plain HTTP, so trust the Wi-Fi you join; add TLS before using an untrusted network.
    ThreadingHTTPServer(("0.0.0.0", 8765), Handler).serve_forever()


if __name__ == "__main__":
    main()
