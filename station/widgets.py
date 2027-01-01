"""Reusable presentation pieces. None of them talk to the robot."""
import math
import sys
import time

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

import theme
from status import LEVEL


def restyle(widget, name, value):
    """Set a style-sheet property and apply it."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def animations_on():
    """False when "Animation effects" is switched off in Windows."""
    if sys.platform != "win32":
        return True
    import ctypes
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # SPI_GETCLIENTAREAANIMATION
    return bool(on.value)


def animate(owner, milliseconds, step, done):
    animation = QVariantAnimation(owner)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(milliseconds)
    animation.setEasingCurve(QEasingCurve.OutCubic)
    animation.valueChanged.connect(step)
    animation.finished.connect(done)
    return animation


class Transition(QWidget):
    """A picture of what was on screen, taken off the new content: wiped by an amber edge, or faded."""

    SLATS = 6

    def __init__(self, host):
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)  # the new page is usable at once
        self.shot, self.progress, self.direction = None, 0.0, 0
        self.animation = animate(self, 320, self.advance, self.hide)
        self.hide()

    def play(self, direction=0):
        """Call before changing the content. 1 wipes leftwards, -1 rightwards, 0 fades."""
        host = self.parentWidget()
        self.animation.stop()
        self.hide()  # keeps this overlay out of the picture
        if not (host.isVisible() and animations_on()):
            return
        window = host.window()
        self.shot = window.grab(QRect(host.mapTo(window, QPoint()), host.size()))  # includes the background
        self.direction, self.progress = direction, 0.0
        self.setGeometry(host.rect())
        self.show()
        self.raise_()
        self.animation.start()

    def advance(self, value):
        self.progress = value
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        if not self.direction:
            painter.setOpacity(1 - self.progress)
            painter.drawPixmap(0, 0, self.shot)
            return
        width, height = self.width(), self.height()
        slat = height / self.SLATS
        for i in range(self.SLATS):
            gone = max(0.0, min(1.0, self.progress * 1.5 - i * 0.1))  # each slat starts a little later
            edge = width * (1 - gone if self.direction > 0 else gone)
            top = i * slat
            painter.setClipRect(QRectF(0, top, edge, slat) if self.direction > 0 else
                                QRectF(edge, top, width - edge, slat))
            painter.drawPixmap(0, 0, self.shot)
            painter.setClipping(False)
            if 0 < gone < 1:
                painter.fillRect(QRectF(edge - 2, top, 4, slat - 1), QColor(theme.current["accent"]))


class Banner(QWidget):
    """A strip that opens across the content to announce something that has just happened, then closes."""

    def __init__(self, host):
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.text, self.lines, self.progress = "", [], 0.0
        self.animation = animate(self, 2200, self.advance, self.hide)
        self.animation.setEasingCurve(QEasingCurve.Linear)
        self.hide()

    def play(self, text, lines=()):
        host = self.parentWidget()
        if not (host.isVisible() and animations_on()):
            return
        self.animation.stop()
        self.text, self.lines, self.progress = text, list(lines), 0.0
        height = 72 + 26 * len(self.lines)
        self.setGeometry(0, (host.height() - height) // 2, host.width(), height)
        self.show()
        self.raise_()
        self.animation.start()

    def advance(self, value):
        self.progress = value
        self.update()

    def paintEvent(self, _):
        colors = theme.current
        painter = QPainter(self)
        opening = max(0.0, min(1.0, self.progress / 0.1, (1 - self.progress) / 0.1))
        band = QRectF(0, 0, self.width() * opening, self.height())
        band.moveCenter(QPointF(self.width() / 2, self.height() / 2))
        painter.fillRect(band, QColor(colors["panel"]))
        for y in (0, self.height() - 3):
            painter.fillRect(QRectF(band.left(), y, band.width(), 3), QColor(colors["accent"]))
        painter.setClipRect(band)
        painter.setFont(mono(22))
        painter.setPen(QColor(colors["text"]))
        typed = int(len(self.text) * min(1.0, max(0.0, self.progress - 0.08) / 0.17))
        painter.drawText(QRectF(0, 16, self.width(), 30), Qt.AlignCenter, self.text[:typed])
        painter.setFont(mono(14))
        left = self.width() / 2 - 190
        for i, (name, value) in enumerate(self.lines):
            if self.progress < 0.25 + i * 0.1:
                break
            row = QRectF(left, 56 + i * 26, 380, 22)
            painter.fillRect(QRectF(row.left() - 18, row.top() + 7, 8, 8), QColor(colors["accent"]))
            painter.setPen(QColor(colors["muted"]))
            painter.drawText(row, Qt.AlignLeft | Qt.AlignVCenter, name)
            painter.setPen(QColor(colors["text"]))
            painter.drawText(row, Qt.AlignRight | Qt.AlignVCenter, value)


def mono(size):
    font = QFont("Consolas")
    font.setPixelSize(size)
    font.setBold(True)
    return font


def pulse(widget, on):
    """Keep repainting while something on the widget is moving."""
    if not hasattr(widget, "pulse_timer"):
        widget.pulse_timer = QTimer(widget, interval=50, timeout=widget.update)
    if on and animations_on():
        if not widget.pulse_timer.isActive():
            widget.pulse_timer.start()
    else:
        widget.pulse_timer.stop()


def brackets(painter, box, arm, color, width=2):
    painter.setPen(QPen(QColor(color), width))
    for corner, dx, dy in ((box.topLeft(), arm, arm), (box.topRight(), -arm, arm),
                           (box.bottomLeft(), arm, -arm), (box.bottomRight(), -arm, -arm)):
        painter.drawLine(corner, corner + QPointF(dx, 0))
        painter.drawLine(corner, corner + QPointF(0, dy))


def hazard(painter, rect, color, shift=0.0):
    painter.save()
    painter.setClipRect(rect)
    painter.setPen(QPen(QColor(color), 6))
    x = rect.left() - rect.height() + shift % 18
    while x < rect.right() + rect.height():
        painter.drawLine(QPointF(x, rect.bottom()), QPointF(x + rect.height(), rect.top()))
        x += 18
    painter.restore()


def no_signal(painter, rect, detail):
    """What a view shows when it has nothing: a searching screen that cannot be mistaken for data."""
    colors = theme.current
    now = time.monotonic() if animations_on() else 0.0
    painter.save()
    painter.setClipRect(rect)
    y = rect.top() + rect.height() * (now * 0.35 % 1)
    glow = QColor(colors["muted"])
    for i, alpha in enumerate((70, 34, 16, 8)):  # a scan line and its tail
        glow.setAlpha(alpha)
        painter.fillRect(QRectF(rect.left(), y - i * 5, rect.width(), 2 if not i else 5), glow)
    brackets(painter, rect.adjusted(12, 12, -12, -12), 22, colors["muted"])
    centre = rect.center()
    plate = QRectF(centre.x() - 105, centre.y() - 34, 210, 40)
    for top in (plate.top() - 8, plate.bottom() + 2):
        hazard(painter, QRectF(plate.left(), top, plate.width(), 6), colors["warn"], now * 24)
    painter.setFont(mono(24))
    painter.setPen(QColor(colors["warn"] if now % 1.2 < 0.85 else colors["muted"]))
    painter.drawText(plate, Qt.AlignCenter, "NO SIGNAL")
    painter.restore()
    painter.setPen(QColor(colors["muted"]))
    painter.drawText(QRectF(rect.left() + 16, plate.bottom() + 14, rect.width() - 32, 48),
                     Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, detail)


def label(text="", name=None, **options):
    made = QLabel(text, **options)
    if name:
        made.setObjectName(name)
    return made


def rule():
    line = QFrame(objectName="rule")
    line.setFrameShape(QFrame.NoFrame)
    return line


class Button(QPushButton):
    def __init__(self, text, primary=False):
        super().__init__(text)
        self.label, self.armed = text, None  # used by two-press confirmation
        self.setProperty("primary", primary)
        self.setCursor(Qt.PointingHandCursor)

    def set_label(self, text, primary=False):
        if self.armed is None and self.text() != text:
            self.label = text
            self.setText(text)
        restyle(self, "primary", primary)


class Panel(QFrame):
    """Flat bordered block with a small heading and an optional widget at its right."""

    def __init__(self, heading=None, *items, note=None):
        super().__init__(objectName="panel")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(12, 8, 12, 10)
        self.box.setSpacing(6)
        if heading:
            row = QHBoxLayout()
            row.addWidget(label(heading, "heading"))
            row.addStretch()
            if note:
                row.addWidget(note)
            self.box.addLayout(row)
            self.box.addWidget(rule())
        for item in items:
            self.box.addWidget(item) if isinstance(item, QWidget) else self.box.addLayout(item)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(theme.current["muted"]), 2))
        for corner, dx, dy in ((box.topLeft(), 12, 12), (box.bottomRight(), -12, -12)):
            painter.drawLine(corner, corner + QPointF(dx, 0))
            painter.drawLine(corner, corner + QPointF(0, dy))


class StatusTag(QWidget):
    """Name of a subsystem and its state word, coloured by severity."""

    def __init__(self, name):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(label(name, "muted"))
        self.word = label("UNAVAILABLE", "value")
        row.addWidget(self.word)
        self.state = None
        self.set("UNAVAILABLE")

    def set(self, state, detail=""):
        self.state = state
        if self.word.text() != state:
            self.word.setText(state)
        restyle(self.word, "level", LEVEL[state])
        self.setToolTip(detail)


class Readout(QWidget):
    """Label on the left, monospace value on the right."""

    def __init__(self, name, value="—"):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(label(name, "muted"))
        row.addStretch()
        self.value = label(value, "value")
        row.addWidget(self.value)

    def set(self, text, level=None):
        self.value.setText("—" if text in (None, "") else text)
        restyle(self.value, "level", level)


class SignedBar(QWidget):
    """A commanded value around zero: bar to the right is positive, to the left negative."""

    def __init__(self, name, full, unit):
        super().__init__()
        self.name, self.full, self.unit = name, full, unit
        self.value = None
        self.setMinimumSize(220, 34)

    def set_value(self, value):
        self.value = value
        self.update()

    def text(self):
        return "—" if self.value is None else f"{self.value:+.2f} {self.unit}"

    def fraction(self):
        return 0.0 if self.value is None else max(-1.0, min(1.0, self.value / self.full))

    def paintEvent(self, _):
        colors = theme.current
        painter = QPainter(self)
        painter.setPen(QColor(colors["muted"]))
        painter.drawText(self.rect(), Qt.AlignLeft | Qt.AlignTop, self.name)
        font = painter.font()
        font.setFamily("Consolas")
        painter.setFont(font)
        painter.setPen(QColor(colors["text"]))
        painter.drawText(self.rect(), Qt.AlignRight | Qt.AlignTop, self.text())
        track = QRectF(0, self.height() - 9, self.width(), 5)
        painter.fillRect(track, QColor(colors["line"]))
        middle = self.width() / 2
        reach = self.fraction() * middle
        painter.fillRect(QRectF(min(middle, middle + reach), track.top(), abs(reach), 5), QColor(colors["text"]))
        painter.fillRect(QRectF(middle - 0.5, track.top() - 3, 1, 11), QColor(colors["muted"]))
        painter.end()


def stale_banner(painter, rect, text):
    """Says over a picture that it is not current."""
    painter.fillRect(rect, QColor(0, 0, 0, 120))
    strip = QRectF(rect.left(), rect.center().y() - 16, rect.width(), 32)
    painter.fillRect(strip, QColor(theme.current["panel"]))
    for y in (strip.top() - 6, strip.bottom()):
        hazard(painter, QRectF(strip.left(), y, strip.width(), 6), theme.current["warn"])
    painter.setPen(QColor(theme.current["warn"]))
    painter.drawText(strip, Qt.AlignCenter, text)


class CameraView(QWidget):
    """The camera frame at its own aspect ratio, detections drawn over it."""

    def __init__(self):
        super().__init__()
        self.image, self.boxes, self.target = QImage(), [], None
        self.locked_at = 0.0
        self.status, self.distance = "", None
        self.message, self.stale = "", ""
        self.setMinimumSize(320, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    LOCK_S = 0.45  # brackets closing on a newly acquired person

    def show_frame(self, image, boxes, target, status="", distance=None):
        self.status, self.distance = status or "", distance
        if target and not self.target:
            self.locked_at = time.monotonic()
        self.image, self.boxes, self.target = image, boxes, target
        self.update()

    def clear(self, message):
        self.image, self.boxes, self.target, self.stale = QImage(), [], None, ""
        self.message = message
        self.update()

    def set_stale(self, text):
        """Empty text: the frame is current."""
        if text != self.stale:
            self.stale = text
            self.update()

    def frame_rect(self):
        scale = min(self.width() / self.image.width(), self.height() / self.image.height())
        width, height = self.image.width() * scale, self.image.height() * scale
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def paintEvent(self, _):
        colors = theme.current
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(colors["field"]))
        locking = max(0.0, 1 - (time.monotonic() - self.locked_at) / self.LOCK_S) if animations_on() else 0.0
        pulse(self, self.image.isNull() or (bool(self.target) and locking > 0))
        if self.image.isNull():
            no_signal(painter, QRectF(self.rect()), self.message)
            return painter.end()
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        area = self.frame_rect()
        painter.drawImage(area, self.image)
        scale = area.width() / self.image.width()

        def place(x1, y1, x2, y2):
            return QRectF(area.left() + x1 * scale, area.top() + y1 * scale, (x2 - x1) * scale, (y2 - y1) * scale)

        painter.setPen(QPen(QColor("#c9ced3"), 1))  # other people: silver, over the picture in both themes
        for x1, y1, x2, y2, confidence in self.boxes:
            box = place(x1, y1, x2, y2)
            painter.drawRect(box)
            painter.drawText(box.topLeft() + QPointF(4, 14), f"{confidence:.0%}")
        if self.target:
            box = place(*self.target)
            spread = 40 * locking
            brackets(painter, box.adjusted(-spread, -spread, spread, spread), max(10.0, box.width() / 5),
                     theme.THEMES["dark"]["accent"], 3)
            painter.drawText(box.bottomLeft() + QPointF(4, -6), "LOCKING" if locking else "TARGET")
        if self.stale:
            stale_banner(painter, area, self.stale)
        else:
            self.hud(painter, area)
        painter.end()

    def hud(self, painter, area):
        """Sight marks over a current picture, with what the follower reported for it."""
        light = "#e6e4de"  # over the picture in both themes
        brackets(painter, area.adjusted(10, 10, -10, -10), 28, light)
        centre = area.center()
        painter.setPen(QPen(QColor(light), 1))
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            painter.drawLine(centre + QPointF(dx * 8, dy * 8), centre + QPointF(dx * 24, dy * 24))
        distance = f"{self.distance:.2f} m" if self.distance else ""
        for text, side in ((self.status, Qt.AlignLeft), (distance, Qt.AlignRight)):
            if not text:
                continue
            painter.setFont(mono(16))
            width = painter.fontMetrics().horizontalAdvance(text) + 16
            plate = QRectF(area.left() + 18 if side == Qt.AlignLeft else area.right() - 18 - width,
                           area.top() + 18, width, 26)
            painter.fillRect(plate, QColor(0, 0, 0, 150))
            painter.setPen(QColor(light))
            painter.drawText(plate, Qt.AlignCenter, text)


class Radar(QWidget):
    """Top view of what the LiDAR sees: robot in the middle, front is up."""
    RANGE_M = 4.0
    AVOID_M = 0.8  # the follower starts avoiding here

    def __init__(self):
        super().__init__()
        self.bins = []  # cm per bin, counter-clockwise from the front; 0 = nothing
        self.stale = ""
        self.setMinimumSize(220, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_scan(self, bins):
        self.bins, self.stale = bins, ""
        self.update()

    def set_stale(self, text):
        if text != self.stale:
            self.stale = text
            self.update()

    def scale(self):
        return (min(self.width(), self.height()) / 2 - 10) / self.RANGE_M

    def points(self):
        """(x, y, cm) in pixels of every return within range."""
        found = []
        for i, cm in enumerate(self.bins):
            if 0 < cm <= self.RANGE_M * 100:
                angle = 2 * math.pi * i / len(self.bins)
                radius = cm / 100 * self.scale()
                found.append((self.width() / 2 - radius * math.sin(angle),
                              self.height() / 2 - radius * math.cos(angle), cm))
        return found

    def paintEvent(self, _):
        colors = theme.current
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        centre = QPointF(self.width() / 2, self.height() / 2)
        scale = self.scale()
        edge = self.RANGE_M * scale
        painter.setPen(QPen(QColor(colors["line"]), 1, Qt.DotLine))
        painter.drawLine(centre + QPointF(-edge, 0), centre + QPointF(edge, 0))
        painter.drawLine(centre + QPointF(0, -edge), centre + QPointF(0, edge))
        for metres in range(1, int(self.RANGE_M) + 1):
            painter.setPen(QPen(QColor(colors["line"]), 1))
            painter.drawEllipse(centre, metres * scale, metres * scale)
            painter.setPen(QColor(colors["muted"]))
            painter.drawText(centre + QPointF(4, -metres * scale + 12), f"{metres} m")
        painter.setPen(QPen(QColor(colors["warn"]), 1, Qt.DashLine))
        painter.drawEllipse(centre, self.AVOID_M * scale, self.AVOID_M * scale)
        if self.bins and not self.stale and animations_on():  # a sweep, not the LiDAR's real angle
            turn = time.monotonic() * 2.4
            glow = QColor(colors["ok"])
            for i in range(14):
                glow.setAlpha(150 - i * 10)
                painter.setPen(QPen(glow, 2))
                angle = turn - i * 0.035
                painter.drawLine(centre, centre + QPointF(edge * math.cos(angle), edge * math.sin(angle)))
        painter.setPen(Qt.NoPen)
        for x, y, cm in self.points():
            near = cm <= self.AVOID_M * 100
            painter.setBrush(QColor(colors["muted" if self.stale else "error" if near else "text"]))
            painter.drawRect(QRectF(x - 2, y - 2, 4, 4))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(colors["text"]), 1.5))
        painter.drawPolygon([centre + QPointF(0, -11), centre + QPointF(7, 8), centre + QPointF(-7, 8)])
        pulse(self, not self.stale)  # NO SIGNAL or the sweep is moving
        if not self.bins:
            painter.setRenderHint(QPainter.Antialiasing, False)
            no_signal(painter, QRectF(self.rect()), "LiDAR")
        elif self.stale:
            stale_banner(painter, QRectF(self.rect()), self.stale)
        painter.end()


class MapView(QWidget):
    """Occupancy grid with the robot on it. World x is right and y is up; wheel zooms, drag pans.

    With `picking` on, press and drag sets a goal preview (position, then heading). Nothing is sent anywhere.
    """
    goal_changed = Signal(object)  # (x, y, yaw) or None

    def __init__(self):
        super().__init__()
        self.layers = {"robot": True, "trail": True, "lidar": True, "goal": True}
        self.picking = False
        self.setMinimumSize(360, 260)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.clear()

    def clear(self):
        self.meta, self.cells, self.image = None, b"", QImage()
        self.trail, self.scan, self.goal, self.stale = [], [], None, ""
        self.zoom, self.centre, self.drag, self.press = None, None, None, None  # zoom: px per metre
        self.update()

    def show_map(self, meta, cells):
        """cells None keeps the current picture and only moves the robot."""
        if cells is not None:
            self.cells = cells
        elif self.meta is None or (meta["w"], meta["h"]) != (self.meta["w"], self.meta["h"]):
            return
        redraw = cells is not None
        self.meta = meta
        if redraw:
            self.render_grid()
        pose = meta.get("pose")
        if pose and (not self.trail or math.dist(pose[:2], self.trail[-1]) > 0.05):
            self.trail = self.trail[-4999:] + [pose[:2]]
        self.update()

    def render_grid(self):
        """The grid as an image, flipped once so that row 0 is at the bottom."""
        if self.meta is None:
            return
        width, height = self.meta["w"], self.meta["h"]
        image = QImage(self.cells, width, height, width, QImage.Format_Indexed8)
        colors = theme.current
        table = [QColor(colors["field"]).rgb()] * 256  # unknown
        free, wall = QColor(colors["line"]).rgb(), QColor(colors["text"]).rgb()
        for v in range(101):
            table[v] = wall if v >= 65 else free
        image.setColorTable(table)
        self.image = image.transformed(QTransform.fromScale(1, -1))

    def scale(self):
        if self.zoom:
            return self.zoom
        res = self.meta["res"]
        return 0.95 * min(self.width() / (self.meta["w"] * res), self.height() / (self.meta["h"] * res))

    def middle(self):
        if self.centre:
            return self.centre
        res = self.meta["res"]
        return self.meta["ox"] + self.meta["w"] * res / 2, self.meta["oy"] + self.meta["h"] * res / 2

    def to_pixels(self, x, y):
        (cx, cy), scale = self.middle(), self.scale()
        return self.width() / 2 + (x - cx) * scale, self.height() / 2 - (y - cy) * scale

    def to_world(self, px, py):
        (cx, cy), scale = self.middle(), self.scale()
        return cx + (px - self.width() / 2) / scale, cy - (py - self.height() / 2) / scale

    def fit(self):
        self.zoom = self.centre = None
        self.update()

    def center_on_robot(self):
        if self.meta and self.meta.get("pose"):
            self.zoom = self.scale()
            self.centre = tuple(self.meta["pose"][:2])
            self.update()

    def wheelEvent(self, event):
        if not self.meta:
            return
        under = self.to_world(event.position().x(), event.position().y())
        self.zoom = max(5.0, min(800.0, self.scale() * 1.25 ** (event.angleDelta().y() / 120)))
        self.centre = self.middle()
        moved = self.to_world(event.position().x(), event.position().y())
        self.centre = (self.centre[0] + under[0] - moved[0], self.centre[1] + under[1] - moved[1])
        self.update()

    def mousePressEvent(self, event):
        if not self.meta or event.button() != Qt.LeftButton:
            return
        if self.picking:
            self.press = self.to_world(event.position().x(), event.position().y())
            self.goal = (*self.press, 0.0)
        else:
            self.drag = (event.position(), self.middle(), self.scale())
        self.update()

    def mouseMoveEvent(self, event):
        if self.press:
            x, y = self.to_world(event.position().x(), event.position().y())
            if math.dist((x, y), self.press) > 0.05:
                self.goal = (*self.press, math.atan2(y - self.press[1], x - self.press[0]))
        elif self.drag:
            start, (cx, cy), scale = self.drag
            moved = event.position() - start
            self.zoom, self.centre = scale, (cx - moved.x() / scale, cy + moved.y() / scale)
        self.update()

    def mouseReleaseEvent(self, _):
        if self.press:
            self.goal_changed.emit(self.goal)
        self.press = self.drag = None

    def clear_goal(self):
        self.goal = None
        self.goal_changed.emit(None)
        self.update()

    def arrow(self, painter, x, y, yaw, color, filled):
        painter.save()
        painter.translate(QPointF(*self.to_pixels(x, y)))
        painter.rotate(-math.degrees(yaw))  # screen angles run clockwise
        painter.setPen(QPen(QColor(color), 2))
        painter.setBrush(QColor(color) if filled else Qt.NoBrush)
        painter.drawPolygon([QPointF(12, 0), QPointF(-8, 8), QPointF(-4, 0), QPointF(-8, -8)])
        painter.restore()

    def paintEvent(self, _):
        colors = theme.current
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(colors["field"]))
        pulse(self, self.meta is None)
        if self.meta is None:
            no_signal(painter, QRectF(self.rect()), self.tr("ยังไม่มีแผนที่"))
            return painter.end()
        res, scale = self.meta["res"], self.scale()
        left, top = self.to_pixels(self.meta["ox"], self.meta["oy"] + self.meta["h"] * res)
        painter.drawImage(QRectF(left, top, self.meta["w"] * res * scale, self.meta["h"] * res * scale), self.image)
        painter.setRenderHint(QPainter.Antialiasing)
        pose = self.meta.get("pose")
        if self.layers["trail"] and len(self.trail) > 1:
            painter.setPen(QPen(QColor(colors["muted"]), 1.5))
            painter.drawPolyline([QPointF(*self.to_pixels(x, y)) for x, y in self.trail])
        if self.layers["lidar"] and pose and self.scan:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(colors["warn"]))
            for i, cm in enumerate(self.scan):
                if cm:
                    angle = pose[2] + 2 * math.pi * i / len(self.scan)
                    spot = self.to_pixels(pose[0] + cm / 100 * math.cos(angle), pose[1] + cm / 100 * math.sin(angle))
                    painter.drawRect(QRectF(spot[0] - 1.5, spot[1] - 1.5, 3, 3))
        if self.layers["goal"] and self.goal:
            self.arrow(painter, *self.goal, colors["accent"], False)
        if self.layers["robot"] and pose:
            self.arrow(painter, *pose, colors["accent"], True)
        metres = next((m for m in (0.5, 1, 2, 5, 10, 20) if m * scale >= 60), 50)
        y = self.height() - 12
        painter.setPen(QPen(QColor(colors["text"]), 2))
        painter.drawLine(QPointF(12, y), QPointF(12 + metres * scale, y))
        painter.drawText(QPointF(12, y - 6), f"{metres} m")
        if self.stale:
            strip = QRectF(0, 0, self.width(), 24)
            painter.fillRect(strip, QColor(colors["panel"]))
            painter.setPen(QColor(colors["warn"]))
            painter.drawText(strip, Qt.AlignCenter, self.stale)
        painter.end()


class Hazard(QWidget):
    """The warning stripe along the top of a console."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(8)

    def paintEvent(self, _):
        painter = QPainter(self)
        hazard(painter, QRectF(self.rect()), theme.current["accent"])


class Blueprint(QWidget):
    """The hangar on the login page: a line drawing of the robot seen from above (body 640 x 310 mm, four
    mecanum wheels) with its real hardware called out. `state` is "standby", "linking" or "failed"; nothing
    here is a measurement.
    """
    STATES = {"standby": ("STANDBY", "muted"), "linking": ("CONNECTING", "accent"), "failed": ("CONNECTION FAILED", "error")}
    # (point on the robot in mm, side of the label, title, detail)
    PARTS = (((0, -318), 1, "CAMERA", "Logitech C922"), ((38, -150), 1, "LiDAR", "RPLIDAR C1"),
             ((-167, -232), -1, "DRIVE", "Mecanum x4"), ((-85, 120), -1, "CONTROL", "Pi 5 + Pico"))
    BOOT_S = 1.6  # the drawing is scanned in when the page appears

    def __init__(self):
        super().__init__()
        self.state = "standby"
        self.born = 0.0
        self.setMinimumSize(420, 420)

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.update()

    def showEvent(self, event):
        self.born = time.monotonic()
        super().showEvent(event)

    def hideEvent(self, event):
        pulse(self, False)
        super().hideEvent(event)

    def paintEvent(self, _):
        colors = theme.current
        moving = animations_on()
        now = time.monotonic() if moving else 0.0
        boot = min(1.0, (now - self.born) / self.BOOT_S) if moving else 1.0
        pulse(self, self.isVisible())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width, height = self.width(), self.height()
        centre = QPointF(width / 2, height / 2)
        unit = min(width / 940, height / 900)  # one unit is a millimetre of the robot
        frame = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        brackets(painter, frame, 26, colors["edge"])

        def pen(color, style=Qt.SolidLine, weight=1):
            made = QPen(QColor(colors[color]), weight, style)
            made.setCosmetic(True)
            painter.setPen(made)
            painter.setBrush(Qt.NoBrush)

        painter.save()
        painter.setClipRect(QRectF(0, height * (1 - boot), width, height * boot))
        painter.translate(centre)
        painter.scale(unit, unit)
        pen("line", Qt.DashDotLine)
        painter.drawLine(QPointF(0, -400), QPointF(0, 400))
        painter.drawLine(QPointF(-300, 0), QPointF(300, 0))
        pen("text")
        painter.drawRect(QRectF(-110, -320, 220, 640))  # frame between the wheels
        pen("edge")
        painter.drawRect(QRectF(-85, -295, 170, 590))
        for cx in (-143, 143):
            for cy in (-232, 232):
                wheel = QRectF(cx - 24, cy - 50, 48, 100)
                pen("muted")
                painter.drawRect(wheel)
                slant = 1 if (cx < 0) == (cy < 0) else -1  # X pattern
                painter.save()
                painter.setClipRect(wheel, Qt.IntersectClip)
                for step in range(-90, 100, 20):
                    painter.drawLine(QPointF(cx - 24, cy + step - 24 * slant), QPointF(cx + 24, cy + step + 24 * slant))
                painter.restore()
        pen("text")
        painter.drawRect(QRectF(-34, -332, 68, 26))  # camera
        painter.drawEllipse(QPointF(0, -150), 38, 38)  # LiDAR
        painter.drawEllipse(QPointF(0, -150), 6, 6)
        pen("muted")
        painter.drawPolyline([QPointF(-24, -350), QPointF(0, -377), QPointF(24, -350)])  # front
        ring = QRectF(-70, -220, 140, 140)
        pen("accent", weight=2)
        turn = int(now * 40 % 360 * 16) * (3 if self.state == "linking" else 1)
        for quarter in range(4):
            painter.drawArc(ring, turn + quarter * 90 * 16, 34 * 16)
        painter.restore()

        line = height * ((1 - boot) if boot < 1 else now * 0.16 % 1)  # scan line
        glow = QColor(colors["accent"])
        for i, alpha in enumerate((150, 60, 28, 12)):
            glow.setAlpha(alpha if moving else 0)
            painter.fillRect(QRectF(8, line + i * 4, width - 16, 1 if not i else 4), glow)

        small = mono(12)
        small.setBold(False)
        for i, ((x, y), side, title, detail) in enumerate(self.PARTS):
            if boot < (i + 2) / 6:
                continue
            at = centre + QPointF(x, y) * unit
            elbow = QPointF(centre.x() + side * 205 * unit, at.y())
            end = elbow + QPointF(side * 14, 0)
            pen("edge")
            painter.drawPolyline([at, elbow, end])
            painter.fillRect(QRectF(at.x() - 2, at.y() - 2, 5, 5), QColor(colors["accent"]))
            area = QRectF(end.x() + 6 if side > 0 else end.x() - 206, at.y() - 17, 200, 34)
            align = Qt.AlignLeft if side > 0 else Qt.AlignRight
            painter.setFont(mono(13))
            painter.setPen(QColor(colors["text"]))
            painter.drawText(area, align | Qt.AlignTop, title)
            painter.setFont(small)
            painter.setPen(QColor(colors["muted"]))
            painter.drawText(area, align | Qt.AlignBottom, detail)

        word, color = self.STATES[self.state]
        head = frame.adjusted(16, 12, -16, -14)
        painter.setFont(mono(16))
        painter.setPen(QColor(colors["text"]))
        painter.drawText(head, Qt.AlignLeft | Qt.AlignTop, "GREENHOUSE AMR")
        painter.setPen(QColor(colors[color]))
        if self.state != "linking" or now % 0.8 < 0.55:
            painter.drawText(head, Qt.AlignRight | Qt.AlignTop, word)
        if self.state == "linking":  # no percentage: how long it will take is unknown
            cells = 28
            step = head.width() / cells
            for i in range(cells):
                lit = (i - int(now * 22)) % cells < 7
                painter.fillRect(QRectF(head.left() + i * step, head.bottom() - 10, step - 3, 10),
                                 QColor(colors["accent" if lit else "line"]))


class EventDrawer(QFrame):
    """Collapsible log. The handle keeps the latest error in view until the drawer is opened."""
    LEVELS = {"INFO": "text", "SUCCESS": "ok", "WARNING": "warn", "ERROR": "error"}
    KEEP = 500

    def __init__(self):
        super().__init__(objectName="panel")
        self.unread_error = ""
        self.opened = False
        self.slide = animate(self, 160, self.slide_to, self.settle)
        self.handle = QPushButton(objectName="drawer", cursor=Qt.PointingHandCursor)
        self.handle.clicked.connect(lambda: self.set_open(not self.opened))
        self.alert = label("", "muted")
        self.alert.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.list = QListWidget(objectName="log")
        self.list.setFocusPolicy(Qt.NoFocus)
        row = QHBoxLayout()
        row.addWidget(self.handle)
        row.addWidget(self.alert, 1)
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 2, 8, 2)
        box.addLayout(row)
        box.addWidget(self.list)
        self.set_open(False)

    HEIGHT = 150

    def set_open(self, on):
        self.slide.stop()
        self.start_height = self.list.height() if self.list.isVisibleTo(self) else 0
        self.opened = on
        if on:
            self.unread_error = ""
        if self.isVisible() and animations_on():
            self.list.setFixedHeight(self.start_height)
            self.list.setVisible(True)
            self.slide.start()
        else:
            self.settle()
        self.refresh()

    def slide_to(self, value):
        end = self.HEIGHT if self.opened else 0
        self.list.setFixedHeight(round(self.start_height + (end - self.start_height) * value))

    def settle(self):
        self.list.setFixedHeight(self.HEIGHT)
        self.list.setVisible(self.opened)
        if self.opened:
            self.list.scrollToBottom()

    def add(self, level, text):
        item = QListWidgetItem(f"{time.strftime('%H:%M:%S')}  {level:<7}  {text}")
        item.setData(Qt.UserRole, level)
        item.setForeground(QColor(theme.current[self.LEVELS[level]]))
        self.list.addItem(item)
        while self.list.count() > self.KEEP:
            self.list.takeItem(0)
        self.list.scrollToBottom()
        if level == "ERROR" and not self.opened:
            self.unread_error = text
        self.refresh()

    def recolour(self):
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setForeground(QColor(theme.current[self.LEVELS[item.data(Qt.UserRole)]]))

    def refresh(self):
        opened = self.opened
        self.handle.setText(f"{'▾' if opened else '▸'}  EVENT LOG  ({self.list.count()})")
        last = self.list.item(self.list.count() - 1)
        self.alert.setText("ERROR  " + self.unread_error if self.unread_error else
                           "" if opened or last is None else last.text())
        restyle(self.alert, "level", "error" if self.unread_error else None)
