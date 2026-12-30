"""Calls to the robot's network service (pi_agent.py). Standard library only."""
import json
import re
import urllib.error
import urllib.request

PORT = 8765
# The robot is on the local network: never send the pairing code through a system proxy.
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(host, token, path, body=None):
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        raise RuntimeError("ใส่ชื่อหรือ IP ของหุ่นให้ถูกต้อง")
    if not token.isascii() or not token.isalnum():
        raise RuntimeError("รหัสจับคู่เป็นตัวอักษรอังกฤษหรือตัวเลขเท่านั้น")
    request = urllib.request.Request(
        f"http://{host}:{PORT}{path}", headers={"X-Token": token},
        data=None if body is None else json.dumps(body).encode())
    try:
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
        raise RuntimeError("ติดต่อหุ่นไม่ได้ ตรวจว่าเปิดเครื่องและอยู่เครือข่ายเดียวกัน") from None
