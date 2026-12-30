"""AMR Station: the desktop program on the PC."""
import math
import sys
import threading
import time
from collections import deque

from PySide6.QtCore import QPointF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget)

import client
import theme


def panel(heading, *items):
    frame = QFrame(objectName="panel")
    box = QVBoxLayout(frame)
    box.addWidget(QLabel(heading, objectName="heading"))
    for item in items:
        box.addWidget(item) if isinstance(item, QWidget) else box.addLayout(item)
    return frame


def field(label, secret=False):
    edit = QLineEdit()
    if secret:
        edit.setEchoMode(QLineEdit.Password)
    box = QVBoxLayout()
    caption = QLabel(label)
    caption.setBuddy(edit)
    box.addWidget(caption)
    box.addWidget(edit)
    return box, edit


class Radar(QWidget):
    """Top view of what the LiDAR sees: robot in the middle, front is up."""
    RANGE_M = 4.0
    AVOID_M = 0.8  # the follower starts avoiding here

    def __init__(self):
        super().__init__()
        self.bins = []  # cm per bin, counter-clockwise from the front; 0 = nothing
        self.setMinimumSize(360, 360)

    def show_scan(self, bins):
        self.bins = bins
        self.update()

    def points(self):
        """(x, y) in pixels of every return within range."""
        scale = (min(self.width(), self.height()) / 2 - 16) / self.RANGE_M
        found = []
        for i, cm in enumerate(self.bins):
            if 0 < cm <= self.RANGE_M * 100:
                angle = 2 * math.pi * i / len(self.bins)
                radius = cm / 100 * scale
                found.append((self.width() / 2 - radius * math.sin(angle),
                              self.height() / 2 - radius * math.cos(angle), cm))
        return found

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        text = self.palette().windowText().color()
        faint = QColor(text)
        faint.setAlpha(70)
        centre = QPointF(self.width() / 2, self.height() / 2)
        scale = (min(self.width(), self.height()) / 2 - 16) / self.RANGE_M
        for metres in range(1, int(self.RANGE_M) + 1):
            painter.setPen(QPen(faint, 1))
            painter.drawEllipse(centre, metres * scale, metres * scale)
            painter.drawText(centre + QPointF(4, -metres * scale - 2), f"{metres} ม.")
        painter.setPen(QPen(QColor("#ffb000"), 1, Qt.DashLine))
        painter.drawEllipse(centre, self.AVOID_M * scale, self.AVOID_M * scale)
        painter.setPen(Qt.NoPen)
        for x, y, cm in self.points():
            painter.setBrush(QColor("#ff5c5c") if cm <= self.AVOID_M * 100 else QColor("#3fb950"))
            painter.drawEllipse(QPointF(x, y), 3, 3)
        painter.setBrush(text)
        painter.drawPolygon([centre + QPointF(0, -12), centre + QPointF(8, 8), centre + QPointF(-8, 8)])
        painter.end()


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
        self.setWindowTitle("AMR Station")
        self.resize(820, 700)

        self.state = QLabel(objectName="state", wordWrap=True)
        theme_button = QPushButton("สลับธีม")
        theme_button.clicked.connect(self.toggle_theme)
        header = QHBoxLayout()
        header.addWidget(QLabel("AMR Station", objectName="title"))
        header.addStretch()
        header.addWidget(theme_button)

        host_box, self.host = field("ชื่อหรือ IP ของหุ่น")
        self.host.setText(self.settings.value("host", "poom.local"))
        token_box, self.token = field("รหัสจับคู่", secret=True)
        connect = QPushButton("เชื่อมต่อ", objectName="primary")
        connect.clicked.connect(self.refresh)
        self.token.returnPressed.connect(self.refresh)
        self.network = QLabel("ยังไม่ได้เชื่อมต่อ", wordWrap=True)
        left = QVBoxLayout()
        left.addWidget(panel("หุ่น", host_box, token_box, connect))
        sensors_on = QPushButton("เปิดกล้อง + LiDAR", objectName="primary")
        sensors_on.clicked.connect(self.open_sensors)
        sensors_off = QPushButton("ปิด")
        sensors_off.clicked.connect(self.close_sensors)
        left.addWidget(panel("เช็คกล้องและ LIDAR (ไม่เปิดมอเตอร์)", sensors_on, sensors_off))
        left.addWidget(panel("เครือข่ายของหุ่นตอนนี้", self.network))
        left.addStretch()

        scan = QPushButton("ค้นหาเครือข่าย")
        scan.clicked.connect(self.scan)
        self.networks = QListWidget()
        self.networks.currentItemChanged.connect(
            lambda item, _: item and self.ssid.setText(item.data(Qt.UserRole)))
        ssid_box, self.ssid = field("ชื่อเครือข่าย")
        self.ssid.setMaxLength(32)
        password_box, self.password = field("รหัสผ่าน (เว้นว่างถ้าเคยต่อแล้วหรือไม่มีรหัส)", secret=True)
        self.password.setMaxLength(63)
        join = QPushButton("ให้หุ่นต่อเครือข่ายนี้", objectName="primary")
        join.clicked.connect(self.join)
        hotspot = QPushButton("ให้หุ่นปล่อย Hotspot")
        hotspot.clicked.connect(self.hotspot)
        buttons = QHBoxLayout()
        buttons.addWidget(join)
        buttons.addWidget(hotspot)
        right = panel("WI-FI ของหุ่น", scan, self.networks, ssid_box, password_box, buttons)
        self.actions = [connect, scan, join, hotspot, sensors_on, sensors_off]

        self.detect_button = QPushButton("เริ่มตรวจจับคนบนคอมนี้", objectName="primary")
        self.detect_button.clicked.connect(self.toggle_detection)
        self.video = QLabel("ยังไม่มีภาพ", alignment=Qt.AlignCenter)
        self.video.setMinimumSize(400, 260)
        self.detection_info = QLabel("หยุดอยู่ — หุ่นตรวจจับเองบน Pi", wordWrap=True)
        self.follow_action = QLabel("—", objectName="title", wordWrap=True)
        self.follow_info = QLabel("ยังไม่มีข้อมูลจากโหมดตามคน", wordWrap=True)
        relock = QPushButton("ล็อกคนใหม่")
        relock.clicked.connect(self.reset_target.set)
        camera = panel("กล้องและ YOLO", self.video, self.detection_info,
                       QLabel("โหมดตามคนสั่งให้หุ่น", objectName="heading"),
                       self.follow_action, self.follow_info, relock, self.detect_button)
        self.radar = Radar()
        self.radar_info = QLabel(wordWrap=True)
        lidar = panel("รอบตัวหุ่นจาก LIDAR (สามเหลี่ยม = หุ่น, ด้านบน = หน้า)", self.radar, self.radar_info)
        self.tabs = tabs = QTabWidget()
        tabs.addTab(right, "Wi-Fi")
        tabs.addTab(camera, "กล้อง / YOLO")
        tabs.addTab(lidar, "LiDAR")

        body = QHBoxLayout()
        body.addLayout(left, 2)
        body.addWidget(tabs, 3)
        root = QVBoxLayout(self)
        root.addLayout(header)
        root.addWidget(self.state)
        root.addLayout(body)

        self.apply_theme(self.settings.value("theme", "dark"))
        self.show_follow({})
        self.say("ใส่ที่อยู่หุ่นและรหัสจับคู่ แล้วกดเชื่อมต่อ", "idle")

    def apply_theme(self, name):
        self.theme = name if name in theme.THEMES else "dark"
        self.setStyleSheet(theme.stylesheet(self.theme))

    def toggle_theme(self):
        self.apply_theme("light" if self.theme == "dark" else "dark")
        self.settings.setValue("theme", self.theme)

    def say(self, text, level):
        self.state.setText("● " + text)
        self.state.setProperty("level", level)
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)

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
        self.tabs.setCurrentIndex(1)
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
        self.detect_button.setText("หยุด")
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
            painter.setPen(QPen(QColor("#ffb000"), 6))
            painter.drawRect(x1, y1, x2 - x1, y2 - y1)
            painter.drawText(x1 + 8, y1 + 34, "เป้าหมาย")
        painter.end()
        self.video.setPixmap(QPixmap.fromImage(image).scaled(
            self.video.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.frame_times.append(time.monotonic())
        span = self.frame_times[-1] - self.frame_times[0]
        fps = (len(self.frame_times) - 1) / span if span > 0 else 0.0
        self.detection_info.setText(f"คอมตรวจจับอยู่ • {fps:.0f} FPS • พบ {len(boxes)} คน • YOLO {infer_ms:.0f} ms")
        self.show_follow(follow)
        if self.state.property("level") != "ok":
            self.say("รับภาพจากหุ่นแล้ว", "ok")

    def show_follow(self, follow):
        scan = follow.get("scan", [])
        self.radar.show_scan(scan)
        self.radar_info.setText(
            f"วงประ {Radar.AVOID_M} ม. = ระยะเริ่มหลบ (จุดแดง)  •  สถานะ {follow.get('state', '-')}" if scan
            else "ยังไม่มีข้อมูล LiDAR — กดเริ่มตรวจจับในแท็บ กล้อง / YOLO โดยเปิดระบบบน Pi ไว้")
        command = follow.get("cmd")
        if command is None and "state" not in follow:
            self.follow_action.setText("—")
            self.follow_info.setText("ยังไม่มีข้อมูลจากโหมดตามคน")
            return
        vx, vy, wz = command or (0.0, 0.0, 0.0)
        self.follow_action.setText(client.describe_command(vx, vy, wz) if command else "—")
        distance = follow.get("distance", 0.0)
        lock = {"yes": "ล็อกคนแล้ว", "no": "ยังไม่ล็อก"}.get(follow.get("locked"), "-")
        self.follow_info.setText(
            f"{lock}  •  "
            f"สถานะ {follow.get('state', '-')}  •  ระยะ {f'{distance:.2f} ม.' if distance > 0 else '-'}\n"
            f"หน้า {vx:+.2f} ม./ว.  ข้าง {vy:+.2f} ม./ว.  หมุน {wz:+.2f} rad/s")

    def stopped(self):
        self.stop_detection = None
        self.detect_button.setEnabled(True)
        self.detect_button.setText("เริ่มตรวจจับคนบนคอมนี้")
        self.video.setText("ยังไม่มีภาพ")
        self.show_follow({})
        self.detection_info.setText("หยุดอยู่ — หุ่นตรวจจับเองบน Pi")

    def confirm(self, text):
        return QMessageBox.question(self, "ยืนยันการเปลี่ยนเครือข่าย", text) == QMessageBox.Yes

    def change(self, path, body):
        self.request("กำลังสั่งเปลี่ยนเครือข่าย...", path, self.changing, body)

    def changing(self, _):
        self.password.clear()
        self.network.setText("กำลังเปลี่ยน...")
        self.say("การเชื่อมต่ออาจหลุด รอราว 1 นาที ต่อคอมเข้าเครือข่ายเดียวกับหุ่น แล้วกดเชื่อมต่ออีกครั้ง", "warn")

    def join(self):
        ssid = self.ssid.text()
        if not ssid:
            return self.say("เลือกหรือพิมพ์ชื่อเครือข่ายก่อน", "error")
        if self.confirm(f"ให้หุ่นต่อ {ssid} ?\nถ้าต่อไม่ได้ หุ่นจะกลับไปเครือข่ายเดิม"):
            self.change("/api/wifi", {"ssid": ssid, "password": self.password.text()})

    def hotspot(self):
        if self.confirm("ให้หุ่นปล่อย Hotspot?\nคอมต้องต่อ Wi-Fi ชื่อ AMR-... จึงจะเข้าหุ่นได้"):
            self.change("/api/hotspot", {})


def main():
    application = QApplication(sys.argv)
    window = Station()
    window.show()
    sys.exit(application.exec())


if __name__ == "__main__":
    main()
