"""python -m unittest discover station   (uses a fake nmcli; touches no real network)"""
import json
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import client
import pi_agent

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/greenhouse_vision/greenhouse_vision"))
from remote_link import RemoteLink  # noqa: E402  (the robot side of PC detection)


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

    def test_event_log_skips_flicker_and_repeats(self):
        changes = client.Changes(hold_s=0.5)
        steps = [("a", 0.0), ("a", 0.6), ("a", 1.0), ("b", 1.1), ("a", 1.2), ("a", 2.0), ("b", 2.1), ("b", 2.7)]
        self.assertEqual([v for v, t in steps if changes.update("state", v, t)], ["a", "b"])

    def test_names_resolve_to_ipv4(self):
        self.assertEqual(client.address("localhost"), "127.0.0.1")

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

    def test_sensors_open_without_motors_and_close(self):
        pi_agent.run = fake = Fake()
        fake.connect_fails = False
        process = mock.Mock(pid=42)
        process.poll.return_value = None
        fake_run = lambda *cmd: (1, "") if cmd[0] == "pgrep" else fake(*cmd)
        pi_agent.run = fake_run
        with mock.patch.object(pi_agent.subprocess, "Popen", return_value=process) as popen, \
                mock.patch.object(pi_agent.os.path, "isfile", return_value=True), \
                mock.patch.object(pi_agent.os, "killpg", create=True) as kill, \
                mock.patch("builtins.open", mock.mock_open()):
            self.assertEqual(self.call("/api/sensors", {"on": True}), {"sensors": True})
            self.assertIn("start_motor:=false odometry:=false", popen.call_args[0][0][2])
            self.assertEqual(self.call("/api/sensors", {"on": False}), {"sensors": True})  # poll is faked
            kill.assert_called_once()
            pi_agent.sensors = None
            popen.reset_mock()
            pi_agent.run = lambda *cmd: (0, "") if cmd[0] == "pgrep" else fake(*cmd)
            self.assertIn("already running", self.call("/api/sensors", {"on": True}))
            self.assertIn("true or false", self.call("/api/sensors", {"on": "yes"}))
            popen.assert_not_called()

    def test_sensors_stop_when_the_app_goes_silent(self):
        pi_agent.run = Fake()
        process = mock.Mock(pid=42)
        process.poll.return_value = None
        pi_agent.sensors = process
        try:
            with mock.patch.object(pi_agent.os, "killpg", create=True) as kill:
                self.assertEqual(self.call("/api/ping"), {"sensors": True})
                pi_agent.stop_if_abandoned()
                kill.assert_not_called()
                pi_agent.last_seen -= pi_agent.IDLE_S + 1
                self.call("/api/ping", token="nope")  # a wrong code does not keep them open
                pi_agent.stop_if_abandoned()
                kill.assert_called_once()
        finally:
            pi_agent.sensors = None

    def test_pc_detection_reaches_the_robot(self):
        class Image:
            shape = (480, 640, 3)

        link = RemoteLink("secret123", lambda: (1, time.perf_counter(), Image()), lambda image: b"jpg",
                          status=lambda: {"state": "FOLLOW", "cmd": [0.2, 0.0, -0.3]})
        client.DETECT_PORT = link.start(0)
        stop, errors, seen = threading.Event(), [], {}

        def on_frame(jpeg, boxes, infer_ms, follow):
            seen.update(follow)
            if link.result:  # the second request has delivered the first answer
                stop.set()

        try:
            threading.Timer(5, stop.set).start()
            client.run_detection("127.0.0.1", "secret123", lambda jpeg: ([[1, 2, 3, 4, 0.9]], 5.0),
                                 on_frame, errors.append, stop)
            self.assertEqual(errors, [])
            self.assertEqual(client.describe_command(*seen["cmd"]), "เดินหน้า + เลี้ยวขวา")
            self.assertEqual(link.result["boxes"], [[1, 2, 3, 4, 0.9]])
        finally:
            link.stop()


if __name__ == "__main__":
    unittest.main()
