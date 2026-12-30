"""python -m unittest discover station   (uses a fake nmcli; touches no real network)"""
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

import client
import pi_agent


class Fake:
    def __init__(self, connect_fails=False, amr_active=False):
        self.calls, self.connect_fails, self.amr_active = [], connect_fails, amr_active

    def __call__(self, *cmd):
        self.calls.append(cmd)
        if cmd[0] == "systemctl":
            return (0 if self.amr_active else 3), ""
        if "GENERAL.CONNECTION" in cmd:
            return 0, "GENERAL.CONNECTION:home"
        if "IP4.ADDRESS" in cmd:
            return 0, "192.168.1.10/24"
        if "list" in cmd:
            return 0, "*:70:WPA2:home\n:40::cafe\\:guest\n:90:WPA2:home\n:50:WPA2:"
        if "show" in cmd:
            return 10, "unknown"
        if "connect" in cmd and self.connect_fails:
            return 4, "bad password"
        return 0, ""


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class StationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pi_agent.Handler.token = "secret123"
        pi_agent.Handler.log_message = lambda *a: None
        cls.agent = serve(pi_agent.Handler)
        client.PORT = cls.agent.server_port

    @classmethod
    def tearDownClass(cls):
        cls.agent.shutdown()

    def call(self, path, body=None, token="secret123"):
        try:
            return client.call("127.0.0.1", token, path, body)
        except RuntimeError as e:
            return str(e)

    def test_wrong_code_runs_nothing(self):
        pi_agent.run = fake = Fake()
        self.assertEqual(self.call("/api/wifi", token="nope"), "รหัสจับคู่ไม่ถูกต้อง")
        self.assertIn("รหัสจับคู่", self.call("/api/hotspot", {}, token=""))
        self.assertEqual(fake.calls, [])

    def test_status_and_scan(self):
        pi_agent.run = Fake()
        self.assertEqual(self.call("/api/status")["address"], "192.168.1.10")
        found = self.call("/api/wifi")
        self.assertEqual([(n["ssid"], n["signal"], n["in_use"]) for n in found],
                         [("home", 90, True), ("cafe:guest", 40, False)])

    def test_bad_input_and_running_robot_are_refused(self):
        pi_agent.run = fake = Fake()
        for body in ({"ssid": "-x"}, {"ssid": "a", "password": "short"}, {"ssid": 5}, []):
            self.assertIsInstance(self.call("/api/wifi", body), str, body)
        self.assertEqual(fake.calls, [])
        pi_agent.run = Fake(amr_active=True)
        self.assertIn("stop the robot", self.call("/api/hotspot", {}))

    def test_failed_join_restores_previous_network(self):
        pi_agent.run = fake = Fake(connect_fails=True)
        self.assertEqual(self.call("/api/wifi", {"ssid": "new", "password": "12345678"}), {"ok": True})
        for _ in range(50):
            if pi_agent.last_switch["state"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(pi_agent.last_switch["state"], "failed")
        self.assertIn(("nmcli", "connection", "delete", "id", "new"), fake.calls)
        self.assertEqual(fake.calls[-1], ("nmcli", "--wait", "30", "connection", "up", "home"))


if __name__ == "__main__":
    unittest.main()
