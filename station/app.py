"""AMR Station: the desktop program on the PC."""
import math
import sys
import threading
import time
from collections import deque

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

import client
import theme
from widgets import Button, Gauge, Panel, Radar

STATES = {"AVOID_LEFT": "หลบซ้าย", "AVOID_RIGHT": "หลบขวา", "DISTANCE_OK": "ระยะพอดี",
          "EMERGENCY": "หยุดฉุกเฉิน", "NO RANGE": "วัดระยะคนไม่ได้"}


def field(placeholder, secret=False):
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    edit.setAccessibleName(placeholder)
    if secret:
        edit.setEchoMode(QLineEdit.Password)
    return edit


class Station(QWidget):
    finished = Signal(object, object, object)  # (on_success, result, error) from the worker thread
    frame = Signal(object, object, float, object)  # (jpeg, boxes, infer_ms, follow) from the detection thread
    camera_message = Signal(str, str)          # (text, level)
    camera_stopped = Signal()

    def __init__(self):
        super().__init__()
        self.settings = QSettings("AMR", "Station")
        self.finished.connect(self.done)
        self.frame.connect(self.show_frame)
        self.camera_message.connect(self.camera_say)
        self.camera_stopped.connect(self.stopped)
        self.stop_detection = None
        self.reset_target = threading.Event()
        self.booting_until = 0.0
        self.opened = None  # (host, token) while this window keeps the robot's sensors open
        self.heartbeat = QTimer(self, interval=5000)
        self.heartbeat.timeout.connect(self.ping)
        self.frame_times = deque(maxlen=30)
        self.changes = client.Changes()
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("AMR Station")
        self.resize(1150, 700)

        # Page 1: connect, like a login.
        self.host = field("ชื่อหรือ IP ของหุ่น")
        self.host.setText(self.settings.value("host", "poom.local"))
        self.token = field("รหัสจับคู่", secret=True)
        connect = Button("เชื่อมต่อ", primary=True)
        connect.clicked.connect(self.refresh)
        self.host.returnPressed.connect(self.refresh)
        self.token.returnPressed.connect(self.refresh)
        self.login_state = QLabel(objectName="state", wordWrap=True, alignment=Qt.AlignCenter)
        login_theme = Button("สลับธีม")
        login_theme.clicked.connect(self.toggle_theme)
        card = Panel(None, QLabel("AMR STATION", objectName="title", alignment=Qt.AlignCenter),
                     QLabel("เชื่อมต่อกับหุ่น", objectName="heading", alignment=Qt.AlignCenter),
                     QLabel("ชื่อหรือ IP ของหุ่น"), self.host, QLabel("รหัสจับคู่"), self.token,
                     connect, self.login_state, login_theme)
        card.box.setContentsMargins(28, 24, 28, 24)
        card.box.setSpacing(10)
        card.setFixedWidth(380)
        login = QWidget()
        centre = QVBoxLayout(login)
        centre.addStretch()
        centre.addWidget(card, alignment=Qt.AlignHCenter)
        centre.addStretch()

        # Page 2: the cockpit.
        self.state = QLabel(objectName="state", wordWrap=True)
        self.robot_name = QLabel(objectName="muted")
        network_button = Button("ตั้งค่าเครือข่าย")
        theme_button = Button("สลับธีม")
        theme_button.clicked.connect(self.toggle_theme)
        leave_button = Button("ตัดการเชื่อมต่อ")
        leave_button.clicked.connect(self.leave)
        header = QHBoxLayout()
        header.addWidget(QLabel("AMR STATION", objectName="title"))
        header.addSpacing(8)
        header.addWidget(self.robot_name)
        header.addSpacing(8)
        header.addWidget(self.state, 1)
        for widget in (network_button, theme_button, leave_button):
            header.addWidget(widget)

        # Page 3: network settings, in the same window.
        self.network = QLabel("ยังไม่ได้เชื่อมต่อ", wordWrap=True)
        scan = Button("ค้นหาเครือข่าย")
        scan.clicked.connect(self.scan)
        self.networks = QListWidget()
        self.networks.currentItemChanged.connect(
            lambda item, _: item and self.ssid.setText(item.data(Qt.UserRole)))
        self.ssid = field("ชื่อเครือข่าย")
        self.ssid.setMaxLength(32)
        self.password = field("รหัสผ่าน (เว้นว่างถ้าเคยต่อแล้วหรือไม่มีรหัส)", secret=True)
        self.password.setMaxLength(63)
        join = Button("ให้หุ่นต่อเครือข่ายนี้", primary=True)
        join.clicked.connect(lambda: self.join(join))
        hotspot = Button("ให้หุ่นปล่อย Hotspot")
        hotspot.clicked.connect(lambda: self.hotspot(hotspot))
        buttons = QHBoxLayout()
        buttons.addWidget(join)
        buttons.addWidget(hotspot)
        back = Button("กลับ Dashboard")
        network_state = QLabel(objectName="state", wordWrap=True)
        self.states = [self.login_state, self.state, network_state]
        top = QHBoxLayout()
        top.addWidget(back)
        top.addWidget(network_state, 1)
        network_page = QWidget()
        network_box = QVBoxLayout(network_page)
        network_box.setContentsMargins(0, 0, 0, 0)
        network_box.addWidget(Panel(None, top))
        network_box.addWidget(Panel("เครือข่ายของหุ่นตอนนี้", self.network))
        network_box.addWidget(Panel("Wi-Fi ของหุ่น", scan, self.networks, self.ssid, self.password, buttons), 1)

        self.video = QLabel("ยังไม่มีภาพ", alignment=Qt.AlignCenter)
        self.video.setMinimumSize(320, 220)
        self.video.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.detection_info = QLabel("หุ่นตรวจจับเองบน Pi", objectName="muted")
        self.radar = Radar()
        self.radar_info = QLabel(objectName="muted")
        views = QHBoxLayout()
        camera = Panel("กล้อง", self.video, note=self.detection_info)
        camera.box.setStretch(1, 1)  # the picture gets the height, not the heading
        views.addWidget(camera, 1)
        views.addWidget(Panel("LiDAR  (ด้านบน = หน้าหุ่น)", self.radar, note=self.radar_info), 1)

        self.follow_action = QLabel(objectName="big", wordWrap=True)
        self.follow_info = QLabel(wordWrap=True)
        command = Panel("คำสั่งที่โหมดตามคนให้หุ่น", self.follow_action, self.follow_info)
        command.box.addStretch()
        command.setFixedWidth(250)
        self.gauges = {"vx": Gauge("หน้า / ถอย", 0.5, "ม./ว."), "vy": Gauge("ข้าง", 0.3, "ม./ว."),
                       "wz": Gauge("หมุน", 0.8, "rad/s"), "distance": Gauge("ระยะถึงคน", 3.0, "ม.", signed=False)}
        meters = Panel("ค่าที่วัด", *self.gauges.values())
        meters.setFixedWidth(230)
        self.log = QListWidget(objectName="log", wordWrap=True)
        self.log.setFocusPolicy(Qt.NoFocus)

        sensors_on = Button("เปิดกล้อง + LiDAR", primary=True)
        sensors_on.clicked.connect(self.open_sensors)
        self.detect_button = Button("ตรวจจับคนบนคอม")
        self.detect_button.clicked.connect(self.toggle_detection)
        relock = Button("ล็อกคนใหม่")
        relock.clicked.connect(self.reset_target.set)
        sensors_off = Button("ปิดกล้อง + LiDAR")
        sensors_off.clicked.connect(self.close_sensors)
        controls = Panel(None, sensors_on, self.detect_button, relock, sensors_off)
        controls.box.addStretch()
        controls.setFixedWidth(190)
        self.actions = [connect, scan, join, hotspot, sensors_on, sensors_off]

        bottom = QHBoxLayout()
        bottom.addWidget(command)
        bottom.addWidget(meters)
        bottom.addWidget(Panel("บันทึกเหตุการณ์", self.log), 1)
        bottom.addWidget(controls)
        deck = QWidget()
        deck.setLayout(bottom)
        bottom.setContentsMargins(0, 0, 0, 0)
        deck.setFixedHeight(200)

        dashboard = QWidget()
        root = QVBoxLayout(dashboard)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(Panel(None, header))
        root.addLayout(views, 1)
        root.addWidget(deck)
        self.pages = QStackedWidget()
        for page in (login, dashboard, network_page):
            self.pages.addWidget(page)
        self.dashboard, self.network_page = dashboard, network_page
        network_button.clicked.connect(lambda: self.pages.setCurrentWidget(network_page))
        back.clicked.connect(lambda: self.pages.setCurrentWidget(dashboard))
        QVBoxLayout(self).addWidget(self.pages)

        self.apply_theme(self.settings.value("theme", "dark"))
        self.show_follow({})
        self.say("ใส่รหัสจับคู่ แล้วกดเชื่อมต่อ", "idle")

    def apply_theme(self, name):
        self.theme = name if name in theme.THEMES else "dark"
        self.setStyleSheet(theme.stylesheet(self.theme))

    def toggle_theme(self):
        self.apply_theme("light" if self.theme == "dark" else "dark")
        self.settings.setValue("theme", self.theme)
        self.update()

    def note(self, text):
        self.log.addItem(f"{time.strftime('%H:%M:%S')}  {text}")
        while self.log.count() > 200:
            self.log.takeItem(0)
        self.log.scrollToBottom()

    def say(self, text, level):
        if self.state.text() != "● " + text:
            self.note(text)
        for label in self.states:
            label.setText("● " + text)
            label.setProperty("level", level)
            label.style().unpolish(label)
            label.style().polish(label)

    def request(self, busy_text, path, on_success, body=None):
        """Talk to the robot on a worker thread so the window never freezes."""
        host, token = self.host.text().strip(), self.token.text()
        for button in self.actions:
            button.setEnabled(False)
        self.say(busy_text, "warn")

        def work():
            try:
                self.finished.emit(on_success, client.call(host, token, path, body), None)
            except Exception as e:
                self.finished.emit(on_success, None, str(e))

        threading.Thread(target=work, daemon=True).start()

    def done(self, on_success, result, error):
        for button in self.actions:
            button.setEnabled(True)
        if error:
            self.say("ไม่สำเร็จ: " + error, "error")
        else:
            on_success(result)

    def refresh(self):
        self.request("กำลังเชื่อมต่อ...", "/api/status", self.show_status)

    def show_status(self, status):
        self.settings.setValue("host", self.host.text().strip())
        self.robot_name.setText(self.host.text().strip())
        if self.pages.currentIndex() == 0:
            self.pages.setCurrentWidget(self.dashboard)
        self.network.setText(f"{status['connection'] or 'ไม่มีเครือข่าย'}\nIP {status['address'] or '-'}")
        switch = status["switch"]
        if switch["state"] == "failed":
            self.say("เชื่อมต่อแล้ว แต่การเปลี่ยนเครือข่ายครั้งล่าสุดไม่สำเร็จ: " + switch["message"], "warn")
        else:
            self.say("เชื่อมต่อกับหุ่นแล้ว", "ok")

    def scan(self):
        self.request("กำลังค้นหาเครือข่าย...", "/api/wifi", self.show_networks)

    def show_networks(self, found):
        self.networks.clear()
        for n in found:
            note = ("  •  มีรหัส" if n["secure"] else "") + ("  •  ใช้อยู่" if n["in_use"] else "")
            item = QListWidgetItem(f"{n['ssid']}    {n['signal']}%{note}")
            item.setData(Qt.UserRole, n["ssid"])
            self.networks.addItem(item)
        self.say(f"พบ {len(found)} เครือข่าย", "ok")

    def tell_robot(self, path, body=None, daemon=True):
        """Background request to the robot that opened the sensors; errors don't matter (the Pi times out)."""
        def work(host, token):
            try:
                client.call(host, token, path, body)
            except RuntimeError:
                pass

        threading.Thread(target=work, args=self.opened, daemon=daemon).start()

    def ping(self):
        self.tell_robot("/api/ping")

    def closeEvent(self, event):
        if self.stop_detection:
            self.stop_detection.set()
        if self.opened:
            self.heartbeat.stop()
            # Not a daemon: the process stays until the request is sent, without freezing the window.
            self.tell_robot("/api/sensors", {"on": False}, daemon=False)
        super().closeEvent(event)

    def open_sensors(self):
        self.opened = (self.host.text().strip(), self.token.text())
        self.heartbeat.start()
        self.request("กำลังสั่งเปิดกล้องและ LiDAR...", "/api/sensors", self.sensors_opened, {"on": True})

    def sensors_opened(self, _):
        self.booting_until = time.monotonic() + 40
        if self.stop_detection is None:
            self.toggle_detection()

    def close_sensors(self):
        self.opened = None
        self.heartbeat.stop()
        if self.stop_detection:
            self.stop_detection.set()
        self.request("กำลังปิดกล้องและ LiDAR...", "/api/sensors",
                     lambda _: self.say("ปิดกล้องและ LiDAR แล้ว", "ok"), {"on": False})

    def camera_say(self, text, level):
        if level == "error" and time.monotonic() < self.booting_until:
            text, level = "รอกล้องและ LiDAR บนหุ่น ราว 20 วินาที...", "warn"
        self.say(text, level)

    def toggle_detection(self):
        if self.stop_detection:
            self.stop_detection.set()
            self.detect_button.setEnabled(False)
            return
        self.stop_detection = stop = threading.Event()
        self.frame_times.clear()
        self.detect_button.setText("หยุดตรวจจับ")
        self.say("กำลังโหลดโมเดล YOLO...", "warn")
        host, token = self.host.text().strip(), self.token.text()

        def work():
            try:
                import yolo  # slow to import and optional: the network page works without it
                client.run_detection(host, token, yolo.load(), self.frame.emit,
                                     lambda text: self.camera_message.emit(text, "error"), stop,
                                     self.reset_target)
            except Exception as e:
                self.camera_message.emit("ตรวจจับไม่ได้: " + str(e), "error")
            self.camera_stopped.emit()

        threading.Thread(target=work, daemon=True).start()

    def show_frame(self, jpeg, boxes, infer_ms, follow):
        if self.stop_detection is None or self.stop_detection.is_set():
            return
        image = QImage.fromData(jpeg)
        painter = QPainter(image)
        painter.setPen(QPen(QColor(theme.THEMES[self.theme]["ok"]), 3))
        for x1, y1, x2, y2, confidence in boxes:
            painter.drawRect(int(x1), int(y1), int(x2 - x1), int(y2 - y1))
            painter.drawText(int(x1) + 4, int(y1) + 16, f"{confidence:.0%}")
        if "target" in follow:  # the person the robot follows
            x1, y1, x2, y2 = follow["target"]
            painter.setPen(QPen(QColor(theme.current["accent"]), 5))
            arm = max(12, (x2 - x1) // 5)
            for x, dx in ((x1, arm), (x2, -arm)):
                for y, dy in ((y1, arm), (y2, -arm)):
                    painter.drawLine(x, y, x + dx, y)
                    painter.drawLine(x, y, x, y + dy)
            painter.drawText(x1 + 8, y1 + 30, "เป้าหมาย")
        painter.end()
        self.video.setPixmap(QPixmap.fromImage(image).scaled(
            self.video.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.frame_times.append(time.monotonic())
        span = self.frame_times[-1] - self.frame_times[0]
        fps = (len(self.frame_times) - 1) / span if span > 0 else 0.0
        self.detection_info.setText(f"{fps:.0f} FPS  พบ {len(boxes)} คน  YOLO {infer_ms:.0f} ms")
        self.show_follow(follow)
        if self.state.property("level") != "ok":
            self.say("รับภาพจากหุ่นแล้ว", "ok")

    def show_follow(self, follow):
        scan = follow.get("scan", [])
        self.radar.show_scan(scan)
        self.radar_info.setText(f"วงประ {Radar.AVOID_M} ม. = เริ่มหลบ" if scan else "ยังไม่มีข้อมูล")
        command = follow.get("cmd")
        vx, vy, wz = command or (None, None, None)
        distance = follow.get("distance") or None
        for key, value in (("vx", vx), ("vy", vy), ("wz", wz), ("distance", distance)):
            self.gauges[key].set_value(value)
        state = STATES.get(follow.get("state"), follow.get("state"))
        lock = {"yes": "ล็อกคนแล้ว", "no": "ยังไม่ล็อกคน"}.get(follow.get("locked"))
        self.follow_action.setText(client.describe_command(vx, vy, wz) if command else "—")
        self.follow_info.setText("  ".join(filter(None, (state, lock))) or "ยังไม่มีข้อมูลจากโหมดตามคน")
        seen = None
        if follow.get("locked") == "yes":
            seen = "พบเป้าหมาย" if "target" in follow else "มองไม่เห็นเป้าหมาย"
        now = time.monotonic()
        for key, value in (("state", state), ("lock", lock), ("seen", seen)):
            if self.changes.update(key, value, now):
                self.note(value)

    def stopped(self):
        self.stop_detection = None
        self.detect_button.setEnabled(True)
        self.detect_button.setText("ตรวจจับคนบนคอม")
        self.video.setText("ยังไม่มีภาพ")
        self.show_follow({})
        self.detection_info.setText("หุ่นตรวจจับเองบน Pi")

    def confirmed(self, button, what):
        """True on the second press within 6 s: a confirmation without a popup."""
        if button.armed == what:
            self.disarm(button)
            return True
        self.disarm(button)
        button.label, button.armed = button.text(), what
        button.setText("กดอีกครั้งเพื่อยืนยัน")
        QTimer.singleShot(6000, button, lambda: self.disarm(button))
        return False

    def disarm(self, button):
        if button.armed is not None:
            button.setText(button.label)
            button.armed = None

    def leave(self):
        """Back to the login page; whatever this window opened on the robot is closed."""
        if self.stop_detection:
            self.stop_detection.set()
        if self.opened:
            self.tell_robot("/api/sensors", {"on": False})
            self.opened = None
            self.heartbeat.stop()
        self.pages.setCurrentIndex(0)
        self.say("ตัดการเชื่อมต่อแล้ว", "idle")

    def change(self, path, body):
        self.request("กำลังสั่งเปลี่ยนเครือข่าย...", path, self.changing, body)

    def changing(self, _):
        self.password.clear()
        self.network.setText("กำลังเปลี่ยน...")
        self.leave()
        self.say("การเชื่อมต่ออาจหลุด รอราว 1 นาที ต่อคอมเข้าเครือข่ายเดียวกับหุ่น แล้วกดเชื่อมต่ออีกครั้ง", "warn")

    def join(self, button):
        ssid = self.ssid.text()
        if not ssid:
            return self.say("เลือกหรือพิมพ์ชื่อเครือข่ายก่อน", "error")
        if not self.confirmed(button, ssid):
            return self.say(f"กดอีกครั้งเพื่อให้หุ่นต่อ {ssid} (ถ้าต่อไม่ได้จะกลับเครือข่ายเดิม)", "warn")
        self.change("/api/wifi", {"ssid": ssid, "password": self.password.text()})

    def hotspot(self, button):
        if not self.confirmed(button, "hotspot"):
            return self.say("กดอีกครั้งเพื่อให้หุ่นปล่อย Hotspot (คอมต้องต่อ Wi-Fi ชื่อ AMR-...)", "warn")
        self.change("/api/hotspot", {})


def main():
    application = QApplication(sys.argv)
    window = Station()
    window.show()
    sys.exit(application.exec())


if __name__ == "__main__":
    main()
