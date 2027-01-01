"""The module pages: layout and widgets only. app.py connects them to the robot.

User-facing text goes through self.tr() so a Qt translation file can be added without touching the layout.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QScrollArea,
                               QVBoxLayout, QWidget)

from widgets import (Blueprint, Button, CameraView, Hazard, MapView, Panel, Radar, Readout, SignedBar, StatusTag,
                     label, rule)


def field(placeholder, secret=False):
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    edit.setAccessibleName(placeholder)
    if secret:
        edit.setEchoMode(QLineEdit.Password)
    return edit


def row(*widgets, stretch=False):
    box = QHBoxLayout()
    for widget in widgets:
        box.addWidget(widget) if isinstance(widget, QWidget) else box.addLayout(widget)
    if stretch:
        box.addStretch()
    return box


def scrolling(content):
    """Keeps a tall page usable on small or scaled screens."""
    content.setObjectName("scrolled")
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


class Page(QWidget):
    def __init__(self):
        super().__init__()
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(8)


class ConnectionPage(Page):
    def __init__(self):
        super().__init__()
        self.host = field(self.tr("ชื่อหรือ IP ของหุ่น"))
        self.token = field(self.tr("รหัสจับคู่"), secret=True)
        for edit in (self.host, self.token):
            edit.setObjectName("cockpit")
        self.connect_button = Button(self.tr("เชื่อมต่อ"), primary=True)
        self.connect_button.setObjectName("engage")
        self.theme_button = Button(self.tr("สลับธีม"))
        self.message = label("", "muted", wordWrap=True)
        self.tag = StatusTag("ROBOT")
        form = Panel(None, Hazard(), label("AMR STATION", "title"),
                     label(self.tr("สถานีควบคุมและตรวจสอบหุ่นยนต์โรงเรือน"), "muted", wordWrap=True), rule(),
                     label(self.tr("ชื่อหรือ IP ของหุ่น"), "heading"), self.host,
                     label(self.tr("รหัสจับคู่"), "heading"), self.token,
                     self.connect_button, rule(),
                     row(self.tag, stretch=True), self.message, row(self.theme_button, stretch=True))
        form.box.setContentsMargins(28, 20, 28, 22)
        form.box.setSpacing(10)
        form.setFixedWidth(420)
        column = QVBoxLayout()
        column.addStretch()
        column.addWidget(form)
        column.addStretch()
        self.hangar = Blueprint()
        art = Panel(None, self.hangar)
        art.box.setStretch(0, 1)
        layout = QHBoxLayout()
        layout.addLayout(column)
        layout.addWidget(art, 1)
        self.box.addLayout(layout, 1)


class MonitorPage(Page):
    def __init__(self):
        super().__init__()
        self.tags = {key: StatusTag(name) for key, name in (
            ("camera", "CAMERA"), ("lidar", "LIDAR"), ("detection", "PC DETECTION"), ("result", "RESULT TX"))}
        strip = row(*self.tags.values(), stretch=True)
        strip.setSpacing(22)
        self.box.addWidget(Panel(None, strip))

        self.camera = CameraView()
        self.camera_info = label("", "value")
        camera = Panel("CAMERA", self.camera, note=self.camera_info)
        camera.box.setStretch(2, 1)
        self.radar = Radar()
        self.radar_info = label("", "muted")
        lidar = Panel("LIDAR  |  TOP VIEW", self.radar, label(self.tr("ด้านบนคือหน้าหุ่น"), "muted"),
                      note=self.radar_info)
        lidar.box.setStretch(2, 1)
        views = QHBoxLayout()
        views.addWidget(camera, 62)
        views.addWidget(lidar, 38)
        self.box.addLayout(views, 1)

        self.follow = {key: Readout(name) for key, name in (
            ("state", self.tr("สถานะการตาม")), ("command", self.tr("คำสั่งเคลื่อนที่")),
            ("target", self.tr("เป้าหมาย")), ("distance", self.tr("ระยะถึงเป้าหมาย")))}
        following = Panel("PERSON FOLLOWING", *self.follow.values())
        following.box.addStretch()
        self.velocity = {"vx": SignedBar(self.tr("Linear X  (+ หน้า)"), 0.5, "m/s"),
                         "vy": SignedBar(self.tr("Linear Y  (+ ซ้าย)"), 0.3, "m/s"),
                         "wz": SignedBar(self.tr("Angular Z  (+ เลี้ยวซ้าย)"), 0.8, "rad/s")}
        velocity = Panel("COMMANDED VELOCITY", *self.velocity.values(),
                         note=label(self.tr("คำสั่ง ไม่ใช่ค่าที่วัดได้"), "muted"))
        velocity.box.addStretch()
        self.sensors_button = Button(self.tr("เปิดกล้อง + LiDAR"), primary=True)
        self.detect_button = Button(self.tr("เริ่มตรวจจับบนคอม"))
        self.reset_button = Button(self.tr("ล็อกคนใหม่"))
        self.disconnect_button = Button(self.tr("ตัดการเชื่อมต่อ"))
        grid = QGridLayout()
        grid.addWidget(self.sensors_button, 0, 0)
        grid.addWidget(self.detect_button, 0, 1)
        grid.addWidget(self.reset_button, 1, 0)
        grid.addWidget(self.disconnect_button, 1, 1)
        controls = Panel("CONTROLS", grid, label(
            self.tr("การปิดเซนเซอร์ไม่ใช่การหยุดฉุกเฉินของมอเตอร์"), "muted", wordWrap=True))
        controls.box.addStretch()
        deck = QHBoxLayout()
        deck.addWidget(following, 3)
        deck.addWidget(velocity, 3)
        deck.addWidget(controls, 4)
        self.box.addLayout(deck)


class MapPage(Page):
    """A large map and a narrow tool column. Mapping and Navigation both build on it."""

    def __init__(self, title):
        super().__init__()
        self.map = MapView()
        self.map_info = label("", "value")
        canvas = Panel(title, self.map, note=self.map_info)
        canvas.box.setStretch(2, 1)
        self.side = QVBoxLayout()
        self.side.setSpacing(8)
        side = QWidget()
        side.setLayout(self.side)
        self.side.setContentsMargins(0, 0, 0, 0)
        area = scrolling(side)
        area.setFixedWidth(284)
        body = QHBoxLayout()
        body.addWidget(canvas, 1)
        body.addWidget(area)
        self.box.addLayout(body, 1)

    def view_buttons(self):
        fit, centre = Button(self.tr("ดูทั้งแผนที่")), Button(self.tr("กลางที่หุ่น"))
        fit.clicked.connect(self.map.fit)
        centre.clicked.connect(self.map.center_on_robot)
        return row(fit, centre)

    def layer_box(self, key, text):
        box = QCheckBox(text)
        box.setChecked(True)
        box.toggled.connect(lambda on: (self.map.layers.__setitem__(key, on), self.map.update()))
        return box


class MappingPage(MapPage):
    def __init__(self):
        super().__init__("MAP  |  SLAM")
        self.tag = StatusTag("MAP DATA")
        self.start_button = Button(self.tr("เริ่มแผนที่ (ถือเดิน)"), primary=True)
        self.stop_button = Button(self.tr("หยุดทำแผนที่"))
        self.resolution = Readout(self.tr("ความละเอียด"))
        self.size = Readout(self.tr("ขนาดแผนที่"))
        self.position = Readout(self.tr("ตำแหน่งหุ่น"))
        self.name = field(self.tr("ชื่อแผนที่"))
        self.name.setMaxLength(64)
        self.save_button = Button(self.tr("บันทึกแผนที่"))
        self.saved = QListWidget()
        self.saved.setFixedHeight(96)
        self.load_button = Button(self.tr("เปิดแผนที่ที่บันทึก"))
        session = Panel("SESSION", self.tag, self.start_button, self.stop_button,
                        label(self.tr("หยุดทำแผนที่จะปิดกล้องและ LiDAR ด้วย"), "muted", wordWrap=True),
                        self.resolution, self.size, self.position)
        files = Panel("MAP FILES", self.name, self.save_button, self.saved, self.load_button)
        view = Panel("VIEW", self.view_buttons(), self.layer_box("robot", self.tr("หุ่น")),
                     self.layer_box("trail", self.tr("เส้นทางที่ผ่านมา")),
                     self.layer_box("lidar", self.tr("จุด LiDAR สด")))
        for panel in (session, files, view):
            self.side.addWidget(panel)
        self.side.addStretch()


class NavigationPage(MapPage):
    def __init__(self):
        super().__init__("MAP  |  NAVIGATION")
        self.tag = StatusTag("NAV2")
        self.tag.set("UNAVAILABLE", self.tr("ยังไม่มี backend"))
        reason = self.tr("ยังไม่มีระบบนำทาง (Nav2) หน้านี้ใช้เปิดแผนที่และลองวางเป้าหมายเท่านั้น ไม่ส่งคำสั่งไปที่หุ่น")
        self.saved = QListWidget()
        self.saved.setFixedHeight(64)
        self.load_button = Button(self.tr("เปิดแผนที่ที่บันทึก"))
        self.goal_button = Button(self.tr("วางเป้าหมาย (คลิกแล้วลาก)"))
        self.goal_button.setCheckable(True)
        self.goal_button.toggled.connect(lambda on: setattr(self.map, "picking", on))
        self.clear_button = Button(self.tr("ล้างเป้าหมาย"))
        self.clear_button.clicked.connect(self.map.clear_goal)
        self.goal = Readout(self.tr("เป้าหมาย"))
        self.map.goal_changed.connect(lambda g: self.goal.set(
            None if g is None else f"{g[0]:.2f}, {g[1]:.2f} m  {g[2] * 57.2958:.0f}°"))
        self.backend_buttons = [Button(self.tr(text)) for text in (
            "กำหนดตำแหน่งเริ่มต้น", "นำทางไปเป้าหมาย", "ยกเลิกการนำทาง")]
        for button in self.backend_buttons:
            button.setEnabled(False)
            button.setToolTip(reason)
        status = Panel("NAVIGATION", self.tag, label(reason, "muted", wordWrap=True), self.saved,
                       self.load_button, self.goal_button, self.clear_button, self.goal, *self.backend_buttons)
        pending = Panel("ยังไม่มีข้อมูล", *[Readout(name, "UNAVAILABLE") for name in (
            "Localization", "Planned path", "Costmap", "Waypoints", "ETA")])
        view = Panel("VIEW", self.view_buttons(), self.layer_box("goal", self.tr("เป้าหมาย")))
        for panel in (status, view, pending):
            self.side.addWidget(panel)
        self.side.addStretch()


class DiagnosticsPage(Page):
    """Rows without a data source say UNAVAILABLE; they never show a number."""
    GROUPS = (
        ("DRIVE SYSTEM", ("Motor FL", "Motor FR", "Motor RL", "Motor RR", "Encoder count", "Wheel RPM",
                          "Commanded speed", "Measured speed")),
        ("SENSORS", ("Camera", "RPLIDAR C1", "LiDAR returns", "Frame rate", "Inference", "IMU")),
        ("CONTROLLER", ("Robot service", "Network", "IP address", "Pi sensors", "Raspberry Pi Pico",
                        "CPU", "Temperature", "Memory")),
        ("POWER", ("Voltage", "Current", "Power", "Battery")))

    def __init__(self):
        super().__init__()
        self.rows = {}
        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 0, 0)
        for index, (title, names) in enumerate(self.GROUPS):
            for name in names:
                self.rows[name] = Readout(name, "UNAVAILABLE")
            panel = Panel(title, *[self.rows[name] for name in names])
            panel.box.addStretch()
            grid.addWidget(panel, index // 2, index % 2)
        grid.setRowStretch(2, 1)
        self.box.addWidget(scrolling(content))


class NetworkPage(Page):
    def __init__(self):
        super().__init__()
        self.connection = Readout(self.tr("เครือข่ายของหุ่น"))
        self.address = Readout("IP address")
        self.message = label("", "muted", wordWrap=True)
        self.scan_button = Button(self.tr("ค้นหาเครือข่าย"))
        self.networks = QListWidget()
        self.ssid = field(self.tr("ชื่อเครือข่าย"))
        self.ssid.setMaxLength(32)
        self.password = field(self.tr("รหัสผ่าน (เว้นว่างถ้าเคยต่อแล้วหรือไม่มีรหัส)"), secret=True)
        self.password.setMaxLength(63)
        self.join_button = Button(self.tr("ให้หุ่นต่อเครือข่ายนี้"), primary=True)
        self.hotspot_button = Button(self.tr("ให้หุ่นปล่อย Hotspot"))
        current = Panel("CURRENT NETWORK", self.connection, self.address, self.message)
        current.box.addStretch()
        current.setFixedWidth(340)
        wifi = Panel("WI-FI", self.scan_button, self.networks, self.ssid, self.password,
                     row(self.join_button, self.hotspot_button))
        wifi.box.setStretch(3, 1)
        body = QHBoxLayout()
        body.addWidget(current)
        body.addWidget(wifi, 1)
        self.box.addLayout(body, 1)


class SettingsPage(Page):
    def __init__(self, map_folder):
        super().__init__()
        self.theme_button = Button(self.tr("สลับธีม (มืด / สว่าง)"))
        self.theme_name = Readout(self.tr("ธีมปัจจุบัน"))
        look = Panel("APPEARANCE", self.theme_name, row(self.theme_button, stretch=True))
        files = Panel("FILES", label(self.tr("โฟลเดอร์แผนที่"), "muted"),
                      label(map_folder, "value", wordWrap=True))
        language = Panel("LANGUAGE", Readout(self.tr("ภาษาหน้าจอ"), "ไทย / English labels"))
        for panel in (look, files, language):
            panel.setMaximumWidth(640)
            self.box.addWidget(panel)
        self.box.addStretch()
