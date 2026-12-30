"""AMR Station: the desktop program on the PC."""
import sys
import threading

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget)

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


class Station(QWidget):
    finished = Signal(object, object, object)  # (on_success, result, error) from the worker thread

    def __init__(self):
        super().__init__()
        self.settings = QSettings("AMR", "Station")
        self.finished.connect(self.done)
        self.setWindowTitle("AMR Station")
        self.resize(820, 560)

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
        self.actions = [connect, scan, join, hotspot]

        body = QHBoxLayout()
        body.addLayout(left, 2)
        body.addWidget(right, 3)
        root = QVBoxLayout(self)
        root.addLayout(header)
        root.addWidget(self.state)
        root.addLayout(body)

        self.apply_theme(self.settings.value("theme", "dark"))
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
