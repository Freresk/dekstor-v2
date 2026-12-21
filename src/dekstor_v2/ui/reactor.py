"""Animated arc-reactor indicator and voice waveform."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from .icons import STATE_COLORS


class ReactorWidget(QWidget):
    def __init__(self, parent: QWidget | None = None, size: int = 140) -> None:
        super().__init__(parent)
        self._state = "idle"
        self._level = 0.0
        self._angle = 0.0
        self._pulse = 0.0
        self._preferred = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._preferred, self._preferred)

    def set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state = state
        self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))
        if self._state == "listening":
            self.update()

    def _tick(self) -> None:
        self._angle = (self._angle + (2.3 if self._state != "idle" else 0.7)) % 360.0
        self._pulse += 0.055
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        center = QPointF(side / 2, side / 2)
        base = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
        radius = side * 0.46
        # Ambient glow
        glow = QRadialGradient(center, radius)
        strength = 46 + int(26 * math.sin(self._pulse)) + int(self._level * 40)
        glow.setColorAt(0.0, QColor(base.red(), base.green(), base.blue(), strength))
        glow.setColorAt(0.55, QColor(base.red(), base.green(), base.blue(), 16))
        glow.setColorAt(1.0, QColor(base.red(), base.green(), base.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, radius, radius)

        # Tick ring
        painter.setBrush(Qt.BrushStyle.NoBrush)
        tick_pen = QPen(QColor(base.red(), base.green(), base.blue(), 44), max(1.0, side * 0.006))
        painter.setPen(tick_pen)
        ticks = 48
        for index in range(ticks):
            angle = math.radians(index * 360 / ticks)
            inner = radius * 0.86
            outer = radius * (0.94 if index % 4 else 0.99)
            painter.drawLine(
                QPointF(center.x() + math.cos(angle) * inner, center.y() + math.sin(angle) * inner),
                QPointF(center.x() + math.cos(angle) * outer, center.y() + math.sin(angle) * outer),
            )

        # Rotating arc
        arc_pen = QPen(QColor(base.red(), base.green(), base.blue(), 210), max(1.8, side * 0.016))
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        arc_rect = QRectF(center.x() - radius * 0.78, center.y() - radius * 0.78, radius * 1.56, radius * 1.56)
        start = int(-self._angle * 16)
        span = int(-(110 + 35 * math.sin(self._pulse * 0.8)) * 16)
        painter.drawArc(arc_rect, start, span)
        painter.setPen(QPen(QColor(base.red(), base.green(), base.blue(), 100), max(1.0, side * 0.009)))
        painter.drawArc(arc_rect.adjusted(6, 6, -6, -6), int((-self._angle * 1.8 + 180) * 16), int(-45 * 16))

        # Inner ring and core
        painter.setPen(QPen(QColor(base.red(), base.green(), base.blue(), 150), max(1.0, side * 0.008)))
        inner_radius = radius * 0.46
        painter.drawEllipse(center, inner_radius, inner_radius)
        core = QRadialGradient(center, inner_radius)
        core.setColorAt(0.0, QColor(255, 255, 255, 220 if self._state != "idle" else 170))
        core.setColorAt(0.35, QColor(base.red(), base.green(), base.blue(), 180))
        core.setColorAt(1.0, QColor(base.red(), base.green(), base.blue(), 12))
        painter.setBrush(core)
        painter.setPen(Qt.PenStyle.NoPen)
        core_radius = inner_radius * (0.58 + 0.08 * math.sin(self._pulse * 1.4) + self._level * 0.18)
        painter.drawEllipse(center, core_radius, core_radius)

        # Conical sheen
        conical = QConicalGradient(center, -self._angle)
        conical.setColorAt(0.0, QColor(base.red(), base.green(), base.blue(), 0))
        conical.setColorAt(0.35, QColor(base.red(), base.green(), base.blue(), 70))
        conical.setColorAt(0.5, QColor(255, 255, 255, 0))
        conical.setColorAt(1.0, QColor(base.red(), base.green(), base.blue(), 0))
        painter.setBrush(conical)
        painter.drawEllipse(center, radius * 0.70, radius * 0.70)


class WaveformWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._level = 0.0
        self._active = False
        self._phase = 0.0
        self.setFixedHeight(30)
        self.setMinimumWidth(96)
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))

    def _tick(self) -> None:
        self._phase += 0.28
        if self._active:
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor("#42f5a7" if self._active else "#8194ad")
        bars = 18
        width = self.width() / bars
        center = self.height() / 2
        for index in range(bars):
            wave = abs(math.sin(self._phase + index * 0.62))
            amplitude = (0.12 + 0.88 * wave) * (0.30 + self._level * 1.6) if self._active else 0.10
            height = max(2.0, min(self.height() - 4, amplitude * self.height() * 0.76))
            x = index * width + width * 0.25
            painter.setPen(QPen(color, max(1.5, width * 0.42), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(x, center - height / 2), QPointF(x, center + height / 2))
