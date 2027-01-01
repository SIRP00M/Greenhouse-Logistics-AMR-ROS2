"""Station window states with mock data, no robot and no network. python -m unittest discover station"""
import os
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
except ImportError:  # the Pi has no PySide6
    raise unittest.SkipTest("PySide6 is not installed")

import app
import status

qt = QApplication.instance() or QApplication([])
OK_STATUS = {"connection": "Lab", "address": "10.0.0.2", "switch": {"state": "idle", "message": ""},
             "sensors": False}


def jpeg():
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image = QImage(64, 48, QImage.Format_RGB32)
    image.fill(0x404040)
    image.save(buffer, "JPG")
    return bytes(data)


FOLLOW = {"scan": [100] * 180, "cmd": [0.1, 0.0, -0.2], "state": "DISTANCE_OK", "locked": "yes",
          "target": [10, 5, 30, 40], "distance": 1.4}


class WindowTest(unittest.TestCase):
    def setUp(self):
        # no worker threads: requests are recorded and answered by the test
        self.threads = mock.patch.object(app.threading, "Thread").start()
        self.addCleanup(mock.patch.stopall)
        self.w = app.Station()
        self.w.ticker.stop()

    def connect(self):
        self.w.connection.token.setText("secret123")
        self.w.connect_robot()
        success = self.threads.call_args.kwargs["target"]
        with mock.patch.object(app.client, "call", return_value=OK_STATUS):
            success()

    def running(self):
        self.connect()
        self.w.toggle_detection()
        self.w.show_frame(self.w.number, jpeg(), [[1, 2, 3, 4, 0.9]], 8.0, FOLLOW)
        self.w.result_sent(self.w.number)
        self.w.tick()

    def age(self, seconds):
        for name in ("frame_at", "scan_at", "result_at", "ping_at"):
            setattr(self.w, name, getattr(self.w, name) - seconds)
        self.w.tick()

    def test_transitions_play_and_clean_up(self):
        w = self.w
        with mock.patch("widgets.animations_on", return_value=True):
            w.show()
            self.addCleanup(w.hide)
            w.open_page("settings")
            self.assertTrue(w.wipe.isVisible())
            layers = [c for c in w.pages.children() if c.isWidgetType()]
            self.assertIs(layers[-1], w.wipe)  # drawn above the new page
            w.drawer.set_open(True)
            w.toggle_theme()
            self.assertTrue(w.fade.isVisible())
            end = time.monotonic() + 2
            while (w.fade.isVisible() or w.drawer.list.height() < w.drawer.HEIGHT) and time.monotonic() < end:
                qt.processEvents()
            self.assertFalse(w.fade.isVisible() or w.wipe.isVisible())
            self.assertEqual(w.drawer.list.height(), w.drawer.HEIGHT)
            w.drawer.set_open(False)
            while w.drawer.list.isVisibleTo(w.drawer) and time.monotonic() < end:
                qt.processEvents()
            self.assertFalse(w.drawer.list.isVisibleTo(w.drawer))
            w.toggle_theme()  # back to the user's theme

    def test_mech_effects_run_only_while_needed(self):
        w = self.w
        with mock.patch("widgets.animations_on", return_value=True):
            w.show()
            self.addCleanup(w.hide)
            self.connect()
            self.assertTrue(w.banner.isVisible())
            qt.processEvents()
            w.monitor.camera.grab()
            self.assertTrue(w.monitor.camera.pulse_timer.isActive())  # NO SIGNAL is moving
            self.running()
            w.monitor.camera.locked_at = 0  # the lock-on brackets have closed
            w.monitor.camera.grab()
            w.monitor.radar.grab()
            self.assertFalse(w.monitor.camera.pulse_timer.isActive())
            self.assertTrue(w.monitor.radar.pulse_timer.isActive())  # the sweep runs on current data
            w.monitor.radar.set_stale("STALE")
            w.monitor.radar.grab()
            self.assertFalse(w.monitor.radar.pulse_timer.isActive())

    def test_robot_pages_need_a_connection(self):
        w = self.w
        self.assertFalse(w.tabs["monitor"].isEnabled())
        self.assertTrue(w.bar.isHidden() and w.drawer.isHidden())  # only the login page
        hangar = w.connection.hangar
        w.connection.token.setText("wrong")
        w.connect_robot()
        self.assertEqual(hangar.state, "linking")
        work = self.threads.call_args.kwargs["target"]
        with mock.patch.object(app.client, "call", side_effect=RuntimeError("bad code")):
            work()
        self.assertEqual(hangar.state, "failed")
        hangar.grab()
        self.assertFalse(w.monitor.sensors_button.isEnabled())
        self.connect()
        self.assertEqual(w.current(), "monitor")
        self.assertFalse(w.bar.isHidden() or w.drawer.isHidden())
        self.assertTrue(w.tabs["connection"].isHidden())
        self.assertTrue(w.tabs["network"].isEnabled())
        self.assertFalse(any(b.isEnabled() for b in w.navigation.backend_buttons))  # no Nav2 backend
        w.leave()
        self.assertEqual(w.current(), "connection")
        self.assertTrue(w.bar.isHidden())

    def test_live_then_stale_then_offline_never_shows_old_values(self):
        self.running()
        m = self.w.monitor
        self.assertEqual({k: t.state for k, t in m.tags.items()},
                         dict.fromkeys(("camera", "lidar", "detection", "result"), status.LIVE))
        self.assertEqual(m.follow["distance"].value.text(), "1.40 m")
        self.assertEqual(m.velocity["wz"].value, -0.2)
        self.age(3)
        self.assertEqual(m.tags["camera"].state, status.STALE)
        self.assertIn("STALE", m.camera.stale)
        self.assertIn("STALE", m.radar.stale)
        self.assertEqual(m.follow["distance"].value.text(), "—")
        self.assertIsNone(m.velocity["vx"].value)
        self.age(30)
        self.assertEqual(m.tags["lidar"].state, status.OFFLINE)
        self.assertEqual(m.radar.bins, [])

    def test_a_good_frame_does_not_clear_another_subsystems_error(self):
        self.running()
        self.w.show_trouble(self.w.number, "result", "timeout")
        self.w.show_frame(self.w.number, jpeg(), [], 8.0, FOLLOW)
        self.assertEqual(self.w.monitor.tags["camera"].state, status.LIVE)
        self.assertEqual(self.w.monitor.tags["result"].state, status.ERROR)
        self.assertIn("timeout", self.w.drawer.alert.text())  # stays visible until the log is opened
        self.w.show_trouble(self.w.number, "camera", "no picture")
        self.assertEqual(self.w.monitor.tags["camera"].state, status.ERROR)

    def test_controls_follow_the_real_state(self):
        self.connect()
        m = self.w.monitor
        self.assertIn("เปิด", m.sensors_button.text())
        self.w.show_ping(self.w.number, {"sensors": True}, None)
        self.assertIn("ปิด", m.sensors_button.text())
        self.assertFalse(m.reset_button.isEnabled())
        self.w.open_sensors()
        self.assertFalse(m.sensors_button.isEnabled())  # no second command while one is in flight

    def test_lost_robot_and_recovery(self):
        self.connect()
        self.w.show_ping(self.w.number, None, "unreachable")
        self.assertEqual(self.w.robot_tag.state, status.OFFLINE)
        self.assertFalse(self.w.monitor.sensors_button.isEnabled())
        self.w.show_ping(self.w.number, {"sensors": False}, None)
        self.assertEqual(self.w.robot_tag.state, status.LIVE)

    def test_nothing_from_an_old_session_reaches_a_new_one(self):
        self.running()
        old = self.w.number
        self.w.leave()
        self.connect()
        self.w.show_frame(old, jpeg(), [], 8.0, FOLLOW)
        self.w.show_ping(old, {"sensors": True}, None)
        self.w.show_trouble(old, "camera", "late")
        self.w.done(old, self.fail, {}, None)
        self.assertTrue(self.w.monitor.camera.image.isNull())
        self.assertFalse(self.w.sensors)
        self.assertEqual(self.w.camera_error, "")

    def test_live_map_goes_stale_and_theme_switches(self):
        self.connect()
        self.w.open_page("mapping")
        meta = {"w": 4, "h": 3, "res": 0.05, "ox": 0.0, "oy": 0.0, "seq": 1, "pose": [0.1, 0.05, 0.0]}
        self.w.show_map(self.w.number, (meta, bytes(12)))
        self.w.tick()
        self.assertEqual(self.w.mapping.tag.state, status.LIVE)
        self.w.map_at -= 8
        self.w.tick()
        self.assertEqual(self.w.mapping.tag.state, status.STALE)
        self.assertIn("STALE", self.w.mapping.map.stale)
        before = self.w.theme
        self.w.toggle_theme()
        self.assertNotEqual(self.w.theme, before)
        self.w.toggle_theme()

    def test_goal_is_only_a_preview(self):
        view = self.w.navigation.map
        view.resize(400, 300)
        view.show_map({"w": 100, "h": 80, "res": 0.05, "ox": -2.0, "oy": -1.0, "pose": None}, bytes(8000))
        x, y = view.to_world(*view.to_pixels(0.5, 0.25))
        self.assertAlmostEqual(x, 0.5)
        self.assertAlmostEqual(y, 0.25)
        with mock.patch.object(app.client, "call") as call:
            view.picking = True
            view.goal = (0.5, 0.25, 0.0)
            view.clear_goal()
            call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
