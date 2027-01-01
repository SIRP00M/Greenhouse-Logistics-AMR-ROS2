"""AMR Station: the desktop program on the PC.

This file holds the session (what is connected, running and how old the data is); pages.py and widgets.py
only draw it. Everything that talks to the robot runs on a worker thread and reports back with a signal that
carries the session number, so answers from an earlier session are dropped.
"""
import math
import os
import sys
import threading
import time
from collections import deque

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QListWidgetItem,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

import client
import pages
import theme
from status import ERROR, FOLLOW_STATES, FRAME, LEVEL, LIVE, MAP, OFFLINE, PING, STALE, UNAVAILABLE, freshness
from widgets import Banner, EventDrawer, StatusTag, Transition, label, restyle

MAP_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "maps")
# Navigation bar, in order. A module is one line here plus its page class.
# (key, title, needs a connected robot)
MODULES = (("connection", "CONNECTION", False), ("monitor", "MONITOR", True), ("mapping", "MAPPING", True),
           ("navigation", "NAVIGATION", False), ("diagnostics", "DIAGNOSTICS", True),
           ("network", "NETWORK", True), ("settings", "SETTINGS", False))


class Station(QWidget):
    finished = Signal(int, object, object, object)   # (session, on_success, result, error)
    frame = Signal(int, object, object, float, object)  # (session, jpeg, boxes, infer_ms, follow)
    trouble = Signal(int, str, str)                  # (session, "camera" | "result" | "model", message)
    sent = Signal(int)                               # a detection result reached the Pi
    pinged = Signal(int, object, object)             # (session, reply, error)
    map_received = Signal(int, object)               # (session, client.fetch_map result)

    def __init__(self):
        super().__init__()
        self.settings = QSettings("AMR", "Station")
        self.number = 0              # session number
        self.session = None          # (host, token) while connected
        self.opened = None           # (host, token) while this window keeps the robot's sensors open
        self.stop_detection = None
        self.reset_target = threading.Event()
        self.heartbeat = QTimer(self, interval=5000, timeout=self.ping)
        self.ticker = QTimer(self, interval=500, timeout=self.tick)
        self.finished.connect(self.done)
        self.frame.connect(self.show_frame)
        self.trouble.connect(self.show_trouble)
        self.sent.connect(self.result_sent)
        self.pinged.connect(self.show_ping)
        self.map_received.connect(self.show_map)
        self.changes = client.Changes()
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("AMR Station")
        self.setMinimumSize(1040, 600)
        self.resize(1366, 768)
        self.build()
        self.forget_data()
        self.apply_theme(self.settings.value("theme", "dark"))
        self.open_page("connection")
        self.log("INFO", self.tr("ใส่รหัสจับคู่ แล้วกดเชื่อมต่อ"))
        self.say(self.tr("ยังไม่ได้เชื่อมต่อ"), "idle")
        self.tick()
        self.ticker.start()

    # ---------------------------------------------------------------- window
    def build(self):
        self.connection = pages.ConnectionPage()
        self.monitor = pages.MonitorPage()
        self.mapping = pages.MappingPage()
        self.navigation = pages.NavigationPage()
        self.diagnostics = pages.DiagnosticsPage()
        self.network = pages.NetworkPage()
        self.preferences = pages.SettingsPage(MAP_FOLDER)

        bar = self.bar = QFrame(objectName="bar")
        header = QHBoxLayout(bar)
        header.setContentsMargins(12, 0, 12, 0)
        header.setSpacing(2)
        header.addWidget(label("AMR STATION", "brand"))
        header.addSpacing(14)
        self.pages = QStackedWidget()
        self.tabs = {}
        group = QButtonGroup(self)
        for number, (key, title, _) in enumerate(MODULES, 1):
            tab = QPushButton(f"{number:02d} {title}", objectName="tab", checkable=True, cursor=Qt.PointingHandCursor)
            tab.clicked.connect(lambda _, k=key: self.open_page(k))
            group.addButton(tab)
            header.addWidget(tab)
            self.tabs[key] = tab
            self.pages.addWidget(self.page(key))
        header.addStretch()
        self.robot_name = label("", "muted")
        header.addWidget(self.robot_name)
        header.addSpacing(10)
        self.robot_tag = StatusTag("ROBOT")
        header.addWidget(self.robot_tag)

        self.notice = label("", "muted")
        self.drawer = EventDrawer()
        body = QVBoxLayout()
        body.setContentsMargins(8, 6, 8, 8)
        body.setSpacing(6)
        body.addWidget(self.notice)
        body.addWidget(self.pages, 1)
        body.addWidget(self.drawer)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(bar)
        root.addLayout(body, 1)
        self.wipe = Transition(self.pages)   # between modules
        self.fade = Transition(self)         # between themes
        self.banner = Banner(self.pages)     # announcements

        c, m, n = self.connection, self.monitor, self.network
        c.host.setText(self.settings.value("host", "poom.local"))
        c.connect_button.clicked.connect(self.connect_robot)
        c.host.returnPressed.connect(self.connect_robot)
        c.token.returnPressed.connect(self.connect_robot)
        c.theme_button.clicked.connect(self.toggle_theme)
        self.preferences.theme_button.clicked.connect(self.toggle_theme)
        m.sensors_button.clicked.connect(self.toggle_sensors)
        m.detect_button.clicked.connect(self.toggle_detection)
        m.reset_button.clicked.connect(self.reset_person)
        m.disconnect_button.clicked.connect(self.leave)
        n.scan_button.clicked.connect(self.scan)
        n.join_button.clicked.connect(self.join)
        n.hotspot_button.clicked.connect(self.hotspot)
        n.networks.currentItemChanged.connect(lambda item, _: item and n.ssid.setText(item.data(Qt.UserRole)))
        self.mapping.start_button.clicked.connect(self.start_mapping)
        self.mapping.stop_button.clicked.connect(self.close_sensors)
        self.mapping.save_button.clicked.connect(self.save_map)
        for page in (self.mapping, self.navigation):
            page.load_button.clicked.connect(lambda _, p=page: self.load_map(p))
            page.saved.itemDoubleClicked.connect(lambda _, p=page: self.load_map(p))

    def page(self, key):
        return self.preferences if key == "settings" else getattr(self, key)

    def open_page(self, key):
        if key in ("mapping", "navigation"):
            self.list_maps()
        step = self.pages.indexOf(self.page(key)) - self.pages.currentIndex()
        if step:
            self.wipe.play(1 if step > 0 else -1)
        self.pages.setCurrentWidget(self.page(key))
        self.wipe.raise_()  # the stack has just raised the new page over it
        self.tabs[key].setChecked(True)

    def current(self):
        return next(key for key in self.tabs if self.page(key) is self.pages.currentWidget())

    def apply_theme(self, name):
        self.theme = name if name in theme.THEMES else "dark"
        self.setStyleSheet(theme.stylesheet(self.theme))
        self.preferences.theme_name.set("Dark" if self.theme == "dark" else "Light")
        for page in (self.mapping, self.navigation):
            page.map.render_grid()
        self.drawer.recolour()
        self.update()

    def toggle_theme(self):
        self.wipe.animation.stop()
        self.wipe.hide()
        self.fade.play()
        self.apply_theme("light" if self.theme == "dark" else "dark")
        self.settings.setValue("theme", self.theme)

    # ---------------------------------------------------------------- messages
    def log(self, level, text):
        self.drawer.add(level, text)

    def say(self, text, level):
        """The outcome of what the user last asked for."""
        for widget in (self.notice, self.connection.message, self.network.message):
            widget.setText(text)
            restyle(widget, "level", level)

    def report(self, level, text):
        self.say(text, {"INFO": "idle", "SUCCESS": "ok", "WARNING": "warn", "ERROR": "error"}[level])
        self.log(level, text)

    # ---------------------------------------------------------------- session
    def forget_data(self):
        """Nothing from an earlier session stays on screen."""
        self.number += 1
        self.pending = False          # a request to the robot service is in flight
        self.ping_busy = self.map_busy = False
        self.ping_at, self.ping_failed = None, ""
        self.sensors = None           # what the robot service last said
        self.booting_until = 0.0
        self.follow = {}
        self.frame_at = self.scan_at = self.result_at = None
        self.camera_error = self.result_error = self.model_error = ""
        self.frame_times = deque(maxlen=30)
        self.infer_ms, self.people = None, 0
        self.mapping_on = False       # this window asked for SLAM
        self.map_seq, self.map_at, self.map_reply_at = 0, None, None
        self.map_from_file = False
        self.monitor.camera.clear(self.tr("ภาพจะมาเมื่อเริ่มตรวจจับบนคอม"))
        self.monitor.radar.show_scan([])
        self.mapping.map.clear()
        self.network.connection.set(None)
        self.network.address.set(None)
        self.network.networks.clear()

    def connect_robot(self):
        if self.pending or self.session:
            return
        host, token = self.connection.host.text().strip(), self.connection.token.text()

        def connected(status):
            self.session = (host, token)
            self.settings.setValue("host", host)
            self.robot_name.setText(host)
            self.heartbeat.start()
            self.ping_at, self.sensors = time.monotonic(), status.get("sensors")
            self.show_status(status)
            self.report("SUCCESS", self.tr("เชื่อมต่อกับหุ่นแล้ว"))
            self.tick()  # the bars appear before the page transition is drawn
            if status["switch"]["state"] == "failed":
                self.report("WARNING", self.tr("การเปลี่ยนเครือข่ายครั้งล่าสุดไม่สำเร็จ: ") + status["switch"]["message"])
            self.open_page("monitor")
            self.banner.play("CONNECTED", (
                ("UNIT", host), ("ROBOT SERVICE", "OK"), ("NETWORK", status["connection"] or "NONE"),
                ("CAMERA + LiDAR", "ON" if status.get("sensors") else "OFF")))

        self.request(self.tr("กำลังเชื่อมต่อ..."), "/api/status", connected, to=(host, token))

    def request(self, busy_text, path, on_success, body=None, to=None):
        """One request to the robot service, off the GUI thread."""
        host, token = to or self.session
        number = self.number
        self.pending = True
        self.say(busy_text, "warn")

        def work():
            try:
                self.finished.emit(number, on_success, client.call(host, token, path, body), None)
            except Exception as e:
                self.finished.emit(number, on_success, None, str(e))

        threading.Thread(target=work, daemon=True).start()
        self.tick()

    def done(self, number, on_success, result, error):
        if number != self.number:
            return
        self.pending = False
        if error:
            self.report("ERROR", self.tr("ไม่สำเร็จ: ") + error)
        else:
            on_success(result)
        self.tick()

    def show_status(self, status):
        self.network.connection.set(status["connection"] or self.tr("ไม่มีเครือข่าย"))
        self.network.address.set(status["address"])

    def ping(self):
        """Is the robot still there? Also keeps sensors this window opened alive on the Pi."""
        if not self.session or self.ping_busy:
            return
        self.ping_busy = True
        number, (host, token) = self.number, self.session

        def work():
            try:
                self.pinged.emit(number, client.call(host, token, "/api/ping"), None)
            except Exception as e:
                self.pinged.emit(number, None, str(e))

        threading.Thread(target=work, daemon=True).start()

    def show_ping(self, number, reply, error):
        if number != self.number:
            return
        self.ping_busy = False
        if error:
            if not self.ping_failed:
                self.report("ERROR", self.tr("ติดต่อหุ่นไม่ได้: ") + error)
            self.ping_failed = error
        else:
            if self.ping_failed:
                self.report("SUCCESS", self.tr("ติดต่อหุ่นได้อีกครั้ง"))
            self.ping_failed, self.ping_at, self.sensors = "", time.monotonic(), reply.get("sensors")
        self.tick()

    def tell_robot(self, path, body, daemon=True):
        """Background request to the robot that opened the sensors; errors don't matter (the Pi times out)."""
        def work(host, token):
            try:
                client.call(host, token, path, body)
            except RuntimeError:
                pass

        threading.Thread(target=work, args=self.opened, daemon=daemon).start()

    def closeEvent(self, event):
        if self.stop_detection:
            self.stop_detection.set()
        if self.opened:
            self.heartbeat.stop()
            # Not a daemon: the process stays until the request is sent, without freezing the window.
            self.tell_robot("/api/sensors", {"on": False}, daemon=False)
        super().closeEvent(event)

    def leave(self):
        """Back to the connection page; whatever this window opened on the robot is closed."""
        self.end_detection()
        if self.opened:
            self.tell_robot("/api/sensors", {"on": False})
            self.opened = None
        self.heartbeat.stop()
        self.session = None
        self.robot_name.setText("")
        self.forget_data()
        self.tick()  # the bars leave before the page transition is drawn
        self.open_page("connection")
        self.report("INFO", self.tr("ตัดการเชื่อมต่อแล้ว"))

    # ---------------------------------------------------------------- sensors and detection
    def toggle_sensors(self):
        self.close_sensors() if self.sensors else self.open_sensors()

    def open_sensors(self, mapping=False):
        if self.pending or not self.session:
            return
        self.opened = self.session
        body = {"on": True, "mapping": True} if mapping else {"on": True}

        def opened(_):
            self.sensors, self.mapping_on = True, mapping
            self.booting_until = time.monotonic() + 40
            self.camera_error = ""
            self.report("SUCCESS", self.tr("สั่งเปิดกล้องและ LiDAR แล้ว"))
            if self.stop_detection is None:
                self.toggle_detection()

        self.request(self.tr("กำลังสั่งเปิดกล้องและ LiDAR..."), "/api/sensors", opened, body)

    def close_sensors(self):
        if self.pending or not self.session:
            return
        self.opened = None
        self.end_detection()

        def closed(_):
            self.sensors, self.mapping_on = False, False
            self.report("SUCCESS", self.tr("ปิดกล้องและ LiDAR แล้ว"))

        self.request(self.tr("กำลังปิดกล้องและ LiDAR..."), "/api/sensors", closed, {"on": False})

    def toggle_detection(self):
        if self.stop_detection:
            self.end_detection()
            self.report("INFO", self.tr("หยุดตรวจจับบนคอมแล้ว"))
            return self.tick()
        if not self.session:
            return
        self.stop_detection = stop = threading.Event()
        self.model_error = self.camera_error = self.result_error = ""
        self.frame_at = self.scan_at = self.result_at = None
        self.frame_times.clear()
        self.monitor.camera.clear(self.tr("กำลังโหลดโมเดล YOLO..."))
        self.log("INFO", self.tr("เริ่มตรวจจับบนคอม"))
        number, (host, token) = self.number, self.session

        def work():
            try:
                import yolo  # slow to import and optional: everything else works without it
                client.run_detection(
                    host, token, yolo.load(),
                    lambda *frame: stop.is_set() or self.frame.emit(number, *frame),
                    lambda source, text: stop.is_set() or self.trouble.emit(number, source, text),
                    stop, self.reset_target, lambda: stop.is_set() or self.sent.emit(number))
            except Exception as e:
                stop.is_set() or self.trouble.emit(number, "model", f"{type(e).__name__}: {e}")

        threading.Thread(target=work, daemon=True).start()
        self.tick()

    def end_detection(self):
        if self.stop_detection:
            self.stop_detection.set()
            self.stop_detection = None
        self.follow = {}
        self.frame_at = self.scan_at = self.result_at = None
        self.camera_error = self.result_error = self.model_error = ""
        self.monitor.camera.clear(self.tr("ภาพจะมาเมื่อเริ่มตรวจจับบนคอม"))
        self.monitor.radar.show_scan([])
        self.mapping.map.scan = []

    def reset_person(self):
        self.reset_target.set()
        self.log("INFO", self.tr("สั่งล็อกคนใหม่"))

    def show_frame(self, number, jpeg, boxes, infer_ms, follow):
        if number != self.number or self.stop_detection is None:
            return
        now = time.monotonic()
        if self.camera_error:
            self.log("SUCCESS", self.tr("ภาพจากกล้องกลับมาแล้ว"))
        self.camera_error = ""  # only the camera's own trouble; other subsystems keep theirs
        self.frame_at, self.follow = now, follow
        self.frame_times.append(now)
        self.infer_ms, self.people = infer_ms, len(boxes)
        state = follow.get("state")
        self.monitor.camera.show_frame(QImage.fromData(jpeg), boxes, follow.get("target"),
                                       FOLLOW_STATES.get(state, state), follow.get("distance"))
        self.monitor.camera.set_stale("")
        if follow.get("scan"):
            self.scan_at = now
            self.monitor.radar.show_scan(follow["scan"])
        self.mapping.map.scan = follow.get("scan", [])
        self.tick()
        for key, value in (("state", self.follow_state()), ("lock", None if self.follow.get("locked") == "wait" else self.lock_text()),
                           ("seen", self.seen_text())):
            if self.changes.update(key, value, now):
                self.log("INFO", value)

    def show_trouble(self, number, source, message):
        if number != self.number or self.stop_detection is None:
            return
        if source == "model":
            self.model_error = message
            self.stop_detection.set()
            self.stop_detection = None
            self.monitor.camera.clear(self.tr("ตรวจจับบนคอมไม่ได้ ดูรายละเอียดใน Event Log"))
            self.report("ERROR", self.tr("ตรวจจับบนคอมไม่ได้: ") + message)
        elif source == "camera":
            if time.monotonic() < self.booting_until:
                self.say(self.tr("รอกล้องและ LiDAR บนหุ่น ราว 20 วินาที..."), "warn")
            elif message != self.camera_error:
                self.camera_error = message
                self.report("ERROR", self.tr("กล้อง: ") + message)
        elif message != self.result_error:
            self.result_error = message
            self.report("ERROR", self.tr("ส่งผลตรวจจับ: ") + message)
        self.tick()

    def result_sent(self, number):
        if number != self.number or self.stop_detection is None:
            return
        if self.result_error:
            self.log("SUCCESS", self.tr("ส่งผลตรวจจับได้อีกครั้ง"))
        self.result_error, self.result_at = "", time.monotonic()

    def follow_state(self):
        state = self.follow.get("state")
        return FOLLOW_STATES.get(state, state)

    def lock_text(self):
        if self.follow.get("locked") == "wait":
            return self.tr("รอล็อก ") + f"{math.ceil(self.follow.get('lock_wait', 0))} s"
        return {"yes": self.tr("ล็อกคนแล้ว"), "no": self.tr("ยังไม่ล็อกคน")}.get(self.follow.get("locked"))

    def seen_text(self):
        if self.follow.get("locked") != "yes":
            return None
        return self.tr("พบเป้าหมาย") if "target" in self.follow else self.tr("มองไม่เห็นเป้าหมาย")

    # ---------------------------------------------------------------- maps
    def start_mapping(self):
        button = self.mapping.start_button
        if not self.session or self.pending:
            return
        if self.mapping.map.meta and not self.confirmed(button, "new map"):
            return self.say(self.tr("กดอีกครั้งเพื่อเริ่มแผนที่ใหม่ (แผนที่ที่ยังไม่บันทึกจะหาย)"), "warn")
        self.mapping.map.clear()
        self.map_seq, self.map_at, self.map_reply_at, self.map_from_file = 0, None, None, False
        self.open_sensors(mapping=True)

    def poll_map(self):
        if not self.session or self.map_busy or self.map_from_file:
            return
        if not (self.mapping_on or self.current() == "mapping"):
            return
        self.map_busy = True
        number, (host, token), seq = self.number, self.session, self.map_seq

        def work():
            try:
                self.map_received.emit(number, client.fetch_map(host, token, seq))
            except RuntimeError:
                self.map_received.emit(number, None)

        threading.Thread(target=work, daemon=True).start()

    def show_map(self, number, found):
        if number != self.number:
            return
        self.map_busy = False
        if found is None or self.map_from_file:
            return
        meta, cells = found
        view = self.mapping.map
        view.show_map(meta, cells)
        if view.meta is None:  # the picture was skipped: ask for all of it next time
            self.map_seq = 0
            return
        self.map_reply_at = time.monotonic()
        if meta["seq"] != self.map_seq and cells is not None:
            if self.map_at is None:
                self.log("SUCCESS", self.tr("ได้แผนที่จากหุ่นแล้ว"))
            self.map_seq, self.map_at = meta["seq"], self.map_reply_at

    def save_map(self):
        view = self.mapping.map
        if view.meta is None:
            return
        name = self.mapping.name.text().strip() or time.strftime("map_%Y%m%d_%H%M%S")
        if not client.map_name_ok(name):
            return self.report("ERROR", self.tr("ชื่อแผนที่มีอักขระที่ใช้ไม่ได้"))
        exists = os.path.exists(os.path.join(MAP_FOLDER, name + ".yaml"))
        if exists and not self.confirmed(self.mapping.save_button, name):
            return self.say(self.tr("มีแผนที่ชื่อนี้แล้ว กดอีกครั้งเพื่อเขียนทับ"), "warn")
        try:
            client.save_map(MAP_FOLDER, name, view.meta, view.cells)
        except OSError as e:
            return self.report("ERROR", self.tr("บันทึกแผนที่ไม่สำเร็จ: ") + str(e))
        self.list_maps()
        self.report("SUCCESS", self.tr("บันทึกแผนที่แล้ว: ") + name)

    def list_maps(self):
        try:
            names = sorted(f[:-5] for f in os.listdir(MAP_FOLDER) if f.endswith(".yaml"))
        except OSError:
            names = []
        for page in (self.mapping, self.navigation):
            chosen = page.saved.currentItem().text() if page.saved.currentItem() else None
            page.saved.clear()
            for name in names:
                page.saved.addItem(QListWidgetItem(name))
                if name == chosen:
                    page.saved.setCurrentRow(page.saved.count() - 1)

    def load_map(self, page):
        item = page.saved.currentItem()
        if item is None:
            return self.say(self.tr("เลือกแผนที่ในรายการก่อน"), "warn")
        if page is self.mapping and self.mapping_on:
            return self.say(self.tr("หยุดทำแผนที่ก่อนเปิดไฟล์"), "warn")
        try:
            meta, cells = client.load_map(os.path.join(MAP_FOLDER, item.text() + ".yaml"))
        except (OSError, ValueError, KeyError) as e:
            return self.report("ERROR", self.tr("เปิดแผนที่ไม่ได้: ") + str(e))
        page.map.clear()
        page.map.show_map(meta, cells)
        if page is self.mapping:
            self.map_from_file = True
            self.mapping.name.setText(item.text())
        self.report("INFO", self.tr("เปิดแผนที่จากไฟล์: ") + item.text())
        self.tick()

    # ---------------------------------------------------------------- network
    def scan(self):
        self.request(self.tr("กำลังค้นหาเครือข่าย..."), "/api/wifi", self.show_networks)

    def show_networks(self, found):
        self.network.networks.clear()
        for n in found:
            note = (self.tr("  |  มีรหัส") if n["secure"] else "") + (self.tr("  |  ใช้อยู่") if n["in_use"] else "")
            item = QListWidgetItem(f"{n['ssid']}    {n['signal']}%{note}")
            item.setData(Qt.UserRole, n["ssid"])
            self.network.networks.addItem(item)
        self.report("SUCCESS", self.tr("พบเครือข่าย: ") + str(len(found)))

    def confirmed(self, button, what):
        """True on the second press within 6 s: a confirmation without a popup."""
        if button.armed == what:
            self.disarm(button)
            return True
        self.disarm(button)
        button.label, button.armed = button.text(), what
        button.setText(self.tr("กดอีกครั้งเพื่อยืนยัน"))
        QTimer.singleShot(6000, button, lambda: self.disarm(button))
        return False

    def disarm(self, button):
        if button.armed is not None:
            button.setText(button.label)
            button.armed = None

    def change(self, path, body):
        def changing(_):
            self.network.password.clear()
            self.leave()
            self.report("WARNING", self.tr(
                "การเชื่อมต่ออาจหลุด รอราว 1 นาที ต่อคอมเข้าเครือข่ายเดียวกับหุ่น แล้วกดเชื่อมต่ออีกครั้ง"))

        self.request(self.tr("กำลังสั่งเปลี่ยนเครือข่าย..."), path, changing, body)

    def join(self):
        ssid = self.network.ssid.text()
        if not ssid:
            return self.say(self.tr("เลือกหรือพิมพ์ชื่อเครือข่ายก่อน"), "error")
        if not self.confirmed(self.network.join_button, ssid):
            return self.say(self.tr("กดอีกครั้งเพื่อให้หุ่นต่อเครือข่ายนี้ (ถ้าต่อไม่ได้จะกลับเครือข่ายเดิม): ") + ssid, "warn")
        self.change("/api/wifi", {"ssid": ssid, "password": self.network.password.text()})

    def hotspot(self):
        if not self.confirmed(self.network.hotspot_button, "hotspot"):
            return self.say(self.tr("กดอีกครั้งเพื่อให้หุ่นปล่อย Hotspot (คอมต้องต่อ Wi-Fi ชื่อ AMR-...)"), "warn")
        self.change("/api/hotspot", {})

    # ---------------------------------------------------------------- periodic redraw
    def states(self, now):
        """One state per subsystem, each from its own evidence."""
        detecting = self.stop_detection is not None
        robot = OFFLINE if not self.session or self.ping_failed else freshness(self.ping_at, now, PING)
        camera = ERROR if self.camera_error else freshness(self.frame_at, now, FRAME) if detecting else UNAVAILABLE
        lidar = freshness(self.scan_at, now, FRAME) if detecting else UNAVAILABLE
        detection = (ERROR if self.model_error else OFFLINE if not detecting
                     else freshness(self.frame_at, now, FRAME))
        result = (ERROR if self.result_error else OFFLINE if not detecting
                  else freshness(self.result_at, now, FRAME))
        return {"robot": robot, "camera": camera, "lidar": lidar, "detection": detection, "result": result}

    def tick(self):
        now = time.monotonic()
        states = self.states(now)
        self.robot_tag.set(states["robot"], self.ping_failed)
        self.connection.tag.set(states["robot"], self.ping_failed)
        errors = {"camera": self.camera_error, "detection": self.model_error, "result": self.result_error}
        for key, tag in self.monitor.tags.items():
            tag.set(states[key], errors.get(key, ""))
        self.show_camera(states["camera"], now)
        self.show_lidar(states["lidar"], now)
        self.show_telemetry(states["camera"] == LIVE)
        self.show_controls(states["robot"])
        self.show_mapping(now)
        self.show_diagnostics(states)
        self.poll_map()

    def age(self, stamp, now):
        return "" if stamp is None else f" {now - stamp:.0f} s"

    def show_camera(self, state, now):
        m = self.monitor
        if state in (STALE, OFFLINE, ERROR) and self.frame_at is not None:
            m.camera.set_stale(f"{state}  |  " + self.tr("ภาพเก่า") + self.age(self.frame_at, now))
        parts = []
        if state == LIVE:
            span = self.frame_times[-1] - self.frame_times[0] if self.frame_times else 0
            fps = (len(self.frame_times) - 1) / span if span > 0 else 0.0
            parts = [f"{fps:.0f} FPS", f"YOLO {self.infer_ms:.0f} ms", f"{self.people} " + self.tr("คน"), "PC"]
        m.camera_info.setText("   ".join(parts))

    def show_lidar(self, state, now):
        radar = self.monitor.radar
        if state == STALE:
            radar.set_stale(f"STALE{self.age(self.scan_at, now)}")
        elif state in (OFFLINE, UNAVAILABLE) and radar.bins:
            radar.show_scan([])
        returns = sum(1 for cm in radar.bins if cm)
        self.monitor.radar_info.setText(f"{returns} points   avoid {radar.AVOID_M} m" if state == LIVE else
                                        self.tr("ข้อมูลเก่า") if state == STALE else self.tr("ไม่มีข้อมูล"))

    def show_telemetry(self, live):
        """Follower values older than the limit are blanked, never left looking current."""
        m = self.monitor
        follow = self.follow if live else {}
        command = follow.get("cmd")
        vx, vy, wz = command or (None, None, None)
        for key, value in (("vx", vx), ("vy", vy), ("wz", wz)):
            m.velocity[key].set_value(value)
        m.follow["state"].set(self.follow_state() if live else None)
        m.follow["command"].set(client.describe_command(vx, vy, wz) if command else None)
        m.follow["target"].set((self.seen_text() or self.lock_text()) if live else None)
        distance = follow.get("distance")
        m.follow["distance"].set(f"{distance:.2f} m" if distance else None)

    def show_controls(self, robot):
        m = self.monitor
        ready = bool(self.session) and robot == LIVE and not self.pending
        detecting = self.stop_detection is not None
        self.connection.connect_button.setEnabled(not self.session and not self.pending)
        self.connection.hangar.set_state(
            "linking" if self.pending and not self.session else
            "failed" if self.connection.message.property("level") == "error" else "standby")
        self.connection.host.setEnabled(not self.session)
        self.connection.token.setEnabled(not self.session)
        m.sensors_button.set_label(self.tr("ปิดกล้อง + LiDAR") if self.sensors else self.tr("เปิดกล้อง + LiDAR"),
                                   primary=not self.sensors)
        m.sensors_button.setEnabled(ready)
        m.detect_button.set_label(self.tr("หยุดตรวจจับบนคอม") if detecting else self.tr("เริ่มตรวจจับบนคอม"))
        m.detect_button.setEnabled(bool(self.session) and (detecting or robot == LIVE))
        m.reset_button.setEnabled(detecting and self.frame_at is not None)
        m.disconnect_button.setEnabled(bool(self.session))
        for button in (self.network.scan_button, self.network.join_button, self.network.hotspot_button):
            button.setEnabled(ready)
        self.mapping.start_button.setEnabled(ready)
        self.mapping.stop_button.setEnabled(ready and self.mapping_on)
        self.mapping.save_button.setEnabled(self.mapping.map.meta is not None)
        for part in (self.bar, self.notice, self.drawer):  # logged out, there is only the login page
            part.setVisible(bool(self.session))
        self.tabs["connection"].setVisible(not self.session)
        for key, _, needs_robot in MODULES:
            self.tabs[key].setEnabled(bool(self.session) or not needs_robot)

    def show_mapping(self, now):
        page, view = self.mapping, self.mapping.map
        state = UNAVAILABLE if self.map_from_file else freshness(self.map_at, now, MAP)
        if state == LIVE and self.map_reply_at and now - self.map_reply_at > MAP[0]:
            state = STALE
        page.tag.set(state)
        stale = ""
        if view.meta and self.map_from_file:
            stale = self.tr("แผนที่จากไฟล์")
        elif view.meta and state != LIVE:
            stale = f"{state}  |  " + self.tr("ไม่ใช่แผนที่สด")
        view.stale = stale
        meta = view.meta
        page.resolution.set(f"{meta['res']:.3f} m/cell" if meta else None)
        page.size.set(f"{meta['w'] * meta['res']:.1f} x {meta['h'] * meta['res']:.1f} m" if meta else None)
        pose = meta.get("pose") if meta and state == LIVE else None
        page.position.set(f"{pose[0]:.2f}, {pose[1]:.2f} m" if pose else None)
        page.map_info.setText(page.name.text() if self.map_from_file else "")
        view.update()

    def show_diagnostics(self, states):
        rows = self.diagnostics.rows
        command = self.follow.get("cmd") if states["camera"] == LIVE else None
        known = {
            "Robot service": states["robot"],
            "Network": self.network.connection.value.text(),
            "IP address": self.network.address.value.text(),
            "Pi sensors": None if self.sensors is None or states["robot"] != LIVE else
            ("ON" if self.sensors else "OFF"),
            "Camera": states["camera"],
            "RPLIDAR C1": states["lidar"],
            "LiDAR returns": str(sum(1 for cm in self.monitor.radar.bins if cm)) if states["lidar"] == LIVE else None,
            "Frame rate": self.monitor.camera_info.text().split("   ")[0],
            "Inference": f"{self.infer_ms:.0f} ms" if states["detection"] == LIVE else None,
            "Commanded speed": "{:+.2f} {:+.2f} {:+.2f}".format(*command) if command else None,
        }
        for name, value in known.items():
            value = "UNAVAILABLE" if value in (None, "", "—") else value
            rows[name].set(value, "idle" if value == "UNAVAILABLE" else LEVEL.get(value))


def main():
    application = QApplication(sys.argv)
    window = Station()
    window.show()
    sys.exit(application.exec())


if __name__ == "__main__":
    main()
