"""Custom-painted pieces of the cockpit: cut-corner panels and buttons, segmented gauges, LiDAR scope."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

import theme


def chamfer(rect, cut):
    """Rectangle with the top-left and bottom-right corners cut off."""
    r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
    return QPolygonF([QPointF(r.left() + cut, r.top()), r.topRight(), QPointF(r.right(), r.bottom() - cut),
                      QPointF(r.right() - cut, r.bottom()), r.bottomLeft(), QPointF(r.left(), r.top() + cut)])


class Panel(QFrame):
    def __init__(self, heading=None, *items, note=None):
        super().__init__()
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(12, 8, 12, 10)
        if heading:
            row = QHBoxLayout()
            row.addWidget(QLabel(heading, objectName="heading"))
            row.addStretch()
            if note:
                row.addWidget(note)
            self.box.addLayout(row)
        for item in items:
            self.box.addWidget(item) if isinstance(item, QWidget) else self.box.addLayout(item)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.current["panel"]))
        painter.drawPolygon(chamfer(self.rect(), 14))
        painter.end()


class Button(QPushButton):
    def __init__(self, text, primary=False):
        super().__init__(text)
        self.primary = primary
        self.label, self.armed = text, None  # used by two-press confirmation
        self.setMinimumHeight(32)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def sizeHint(self):
        size = super().sizeHint()
        size.setWidth(self.fontMetrics().horizontalAdvance(self.text()) + 32)
        return size

    def paintEvent(self, _):
        colors = theme.current
        lit = self.isEnabled() and (self.underMouse() or self.hasFocus())
        filled = self.primary and self.isEnabled()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(colors["accent"] if filled else colors["panel"]))
        painter.setPen(QPen(QColor(colors["text"] if lit and filled else colors["accent"] if lit
                                   else colors["border"]), 2 if self.hasFocus() else 1))
        painter.drawPolygon(chamfer(self.rect().adjusted(1, 1, -1, -1), 8))
        painter.setPen(QColor(colors["accent_text"] if filled else
                              colors["text"] if self.isEnabled() else colors["muted"]))
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())
        painter.end()


class Gauge(QWidget):
    """Name, value text and a segmented bar of |value| / full."""

    def __init__(self, name, full, unit, signed=True):
        super().__init__()
        self.name, self.full, self.unit, self.signed = name, full, unit, signed
        self.value = None
        self.setMinimumHeight(30)

    def set_value(self, value):
        self.value = value
        self.update()

    def fraction(self):
        return 0.0 if self.value is None else min(1.0, abs(self.value) / self.full)

    def paintEvent(self, _):
        colors = theme.current
        painter = QPainter(self)
        painter.setPen(QColor(colors["muted"]))
        painter.drawText(self.rect(), Qt.AlignLeft | Qt.AlignTop, self.name)
        painter.setPen(QColor(colors["text"]))
        shown = "-" if self.value is None else f"{self.value:{'+' if self.signed else ''}.2f} {self.unit}"
        painter.drawText(self.rect(), Qt.AlignRight | Qt.AlignTop, shown)
        count = max(1, self.width() // 9)
        for i in range(count):
            lit = i < round(self.fraction() * count)
            painter.fillRect(i * 9, self.height() - 9, 6, 8, QColor(colors["accent" if lit else "border"]))
        painter.end()


class Radar(QWidget):
    """Top view of what the LiDAR sees: robot in the middle, front is up."""
    RANGE_M = 4.0
    AVOID_M = 0.8  # the follower starts avoiding here

    def __init__(self):
        super().__init__()
        self.bins = []  # cm per bin, counter-clockwise from the front; 0 = nothing
        self.setMinimumSize(220, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_scan(self, bins):
        self.bins = bins
        self.update()

    def scale(self):
        return (min(self.width(), self.height()) / 2 - 14) / self.RANGE_M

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
        painter.setPen(QPen(QColor(colors["border"]), 1, Qt.DotLine))
        painter.drawLine(centre + QPointF(-edge, 0), centre + QPointF(edge, 0))
        painter.drawLine(centre + QPointF(0, -edge), centre + QPointF(0, edge))
        for metres in range(1, int(self.RANGE_M) + 1):
            painter.setPen(QPen(QColor(colors["border"]), 1))
            painter.drawEllipse(centre, metres * scale, metres * scale)
            painter.setPen(QColor(colors["muted"]))
            painter.drawText(centre + QPointF(4, -metres * scale - 2), f"{metres} ม.")
        painter.setPen(QPen(QColor(colors["accent"]), 1, Qt.DashLine))
        painter.drawEllipse(centre, self.AVOID_M * scale, self.AVOID_M * scale)
        painter.setPen(Qt.NoPen)
        for x, y, cm in self.points():
            painter.setBrush(QColor(colors["error" if cm <= self.AVOID_M * 100 else "ok"]))
            painter.drawEllipse(QPointF(x, y), 3, 3)
        painter.setBrush(QColor(colors["text"]))
        painter.drawPolygon([centre + QPointF(0, -12), centre + QPointF(8, 8), centre + QPointF(-8, 8)])
        painter.end()
