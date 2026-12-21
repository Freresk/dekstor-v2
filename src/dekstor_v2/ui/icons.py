"""Vector icons drawn at runtime — no external assets required."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)

STATE_COLORS = {
    "idle": "#31d6ff",
    "listening": "#42f5a7",
    "thinking": "#a78bfa",
    "speaking": "#ffbf5a",
    "error": "#ff6b7a",
}


def _pen(color: QColor, width: float = 1.8) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def make_icon(name: str, color: str = "#dceeff", size: int = 24) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QColor(color)
    painter.setPen(_pen(c, max(1.4, size / 14)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    s = size
    if name == "chat":
        painter.drawRoundedRect(QRectF(s * 0.14, s * 0.17, s * 0.72, s * 0.53), s * 0.16, s * 0.16)
        path = QPainterPath(QPointF(s * 0.34, s * 0.70))
        path.lineTo(s * 0.29, s * 0.86)
        path.lineTo(s * 0.52, s * 0.70)
        painter.drawPath(path)
        painter.drawLine(QPointF(s * 0.32, s * 0.37), QPointF(s * 0.68, s * 0.37))
        painter.drawLine(QPointF(s * 0.32, s * 0.50), QPointF(s * 0.56, s * 0.50))
    elif name == "bolt":
        poly = QPolygonF(
            [
                QPointF(s * 0.55, s * 0.08),
                QPointF(s * 0.24, s * 0.55),
                QPointF(s * 0.47, s * 0.55),
                QPointF(s * 0.40, s * 0.92),
                QPointF(s * 0.76, s * 0.42),
                QPointF(s * 0.52, s * 0.42),
            ]
        )
        painter.drawPolygon(poly)
    elif name == "scenario":
        nodes = [(s * 0.27, s * 0.27), (s * 0.73, s * 0.27), (s * 0.5, s * 0.76)]
        painter.drawLine(QPointF(nodes[0][0], nodes[0][1]), QPointF(nodes[1][0], nodes[1][1]))
        painter.drawLine(QPointF(nodes[0][0], nodes[0][1]), QPointF(nodes[2][0], nodes[2][1]))
        painter.drawLine(QPointF(nodes[1][0], nodes[1][1]), QPointF(nodes[2][0], nodes[2][1]))
        for x, y in nodes:
            painter.drawEllipse(QPointF(x, y), s * 0.105, s * 0.105)
    elif name == "settings":
        painter.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.16, s * 0.16)
        for index in range(8):
            angle = math.pi * 2 * index / 8
            inner = QPointF(s * 0.5 + math.cos(angle) * s * 0.23, s * 0.5 + math.sin(angle) * s * 0.23)
            outer = QPointF(s * 0.5 + math.cos(angle) * s * 0.33, s * 0.5 + math.sin(angle) * s * 0.33)
            painter.drawLine(inner, outer)
        painter.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.33, s * 0.33)
    elif name == "mic":
        painter.drawRoundedRect(QRectF(s * 0.37, s * 0.10, s * 0.26, s * 0.48), s * 0.13, s * 0.13)
        path = QPainterPath(QPointF(s * 0.27, s * 0.47))
        path.arcTo(QRectF(s * 0.27, s * 0.32, s * 0.46, s * 0.38), 180, 180)
        painter.drawPath(path)
        painter.drawLine(QPointF(s * 0.5, s * 0.70), QPointF(s * 0.5, s * 0.86))
        painter.drawLine(QPointF(s * 0.35, s * 0.88), QPointF(s * 0.65, s * 0.88))
    elif name == "send":
        poly = QPolygonF(
            [
                QPointF(s * 0.10, s * 0.50),
                QPointF(s * 0.90, s * 0.14),
                QPointF(s * 0.57, s * 0.90),
                QPointF(s * 0.47, s * 0.58),
            ]
        )
        painter.drawPolygon(poly)
        painter.drawLine(QPointF(s * 0.47, s * 0.58), QPointF(s * 0.90, s * 0.14))
    elif name == "plus":
        painter.drawLine(QPointF(s * 0.5, s * 0.18), QPointF(s * 0.5, s * 0.82))
        painter.drawLine(QPointF(s * 0.18, s * 0.5), QPointF(s * 0.82, s * 0.5))
    elif name == "trash":
        painter.drawRoundedRect(QRectF(s * 0.28, s * 0.27, s * 0.44, s * 0.58), s * 0.04, s * 0.04)
        painter.drawLine(QPointF(s * 0.21, s * 0.27), QPointF(s * 0.79, s * 0.27))
        painter.drawLine(QPointF(s * 0.4, s * 0.17), QPointF(s * 0.6, s * 0.17))
        painter.drawLine(QPointF(s * 0.42, s * 0.38), QPointF(s * 0.42, s * 0.72))
        painter.drawLine(QPointF(s * 0.58, s * 0.38), QPointF(s * 0.58, s * 0.72))
    elif name == "edit":
        painter.drawLine(QPointF(s * 0.24, s * 0.76), QPointF(s * 0.70, s * 0.22))
        poly = QPolygonF(
            [QPointF(s * 0.64, s * 0.14), QPointF(s * 0.86, s * 0.32), QPointF(s * 0.76, s * 0.42), QPointF(s * 0.55, s * 0.24)]
        )
        painter.drawPolygon(poly)
        painter.drawLine(QPointF(s * 0.24, s * 0.76), QPointF(s * 0.20, s * 0.88))
    elif name == "play":
        painter.drawPolygon(QPolygonF([QPointF(s * 0.34, s * 0.2), QPointF(s * 0.8, s * 0.5), QPointF(s * 0.34, s * 0.8)]))
    elif name == "stop":
        painter.drawRoundedRect(QRectF(s * 0.28, s * 0.28, s * 0.44, s * 0.44), s * 0.06, s * 0.06)
    elif name == "close":
        painter.drawLine(QPointF(s * 0.28, s * 0.28), QPointF(s * 0.72, s * 0.72))
        painter.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.28, s * 0.72))
    elif name == "minimize":
        painter.drawLine(QPointF(s * 0.25, s * 0.55), QPointF(s * 0.75, s * 0.55))
    elif name == "refresh":
        path = QPainterPath()
        path.arcMoveTo(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6), 40)
        path.arcTo(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6), 40, 285)
        painter.drawPath(path)
        painter.drawLine(QPointF(s * 0.69, s * 0.14), QPointF(s * 0.78, s * 0.29))
        painter.drawLine(QPointF(s * 0.69, s * 0.14), QPointF(s * 0.61, s * 0.26))
    elif name in {"download", "upload"}:
        direction = 1 if name == "download" else -1
        painter.drawLine(QPointF(s * 0.5, s * 0.18), QPointF(s * 0.5, s * 0.63 * direction + s * 0.18 if direction > 0 else s * 0.18))
        painter.drawLine(QPointF(s * 0.32, s * 0.46) if direction > 0 else QPointF(s * 0.32, s * 0.30), QPointF(s * 0.5, s * 0.64) if direction > 0 else QPointF(s * 0.5, s * 0.18))
        painter.drawLine(QPointF(s * 0.68, s * 0.46) if direction > 0 else QPointF(s * 0.68, s * 0.30), QPointF(s * 0.5, s * 0.64) if direction > 0 else QPointF(s * 0.5, s * 0.18))
        painter.drawLine(QPointF(s * 0.22, s * 0.80), QPointF(s * 0.78, s * 0.80))
    elif name == "check":
        painter.drawLine(QPointF(s * 0.2, s * 0.52), QPointF(s * 0.42, s * 0.73))
        painter.drawLine(QPointF(s * 0.42, s * 0.73), QPointF(s * 0.82, s * 0.28))
    elif name == "warning":
        painter.drawPolygon(QPolygonF([QPointF(s * 0.5, s * 0.12), QPointF(s * 0.9, s * 0.84), QPointF(s * 0.1, s * 0.84)]))
        painter.drawLine(QPointF(s * 0.5, s * 0.38), QPointF(s * 0.5, s * 0.58))
        painter.drawPoint(QPointF(s * 0.5, s * 0.69))
    elif name == "copy":
        painter.drawRoundedRect(QRectF(s * 0.32, s * 0.30, s * 0.46, s * 0.52), s * 0.05, s * 0.05)
        painter.drawRoundedRect(QRectF(s * 0.20, s * 0.16, s * 0.46, s * 0.52), s * 0.05, s * 0.05)
    elif name == "volume":
        painter.drawPolygon(QPolygonF([QPointF(s * 0.18, s * 0.40), QPointF(s * 0.35, s * 0.40), QPointF(s * 0.52, s * 0.24), QPointF(s * 0.52, s * 0.76), QPointF(s * 0.35, s * 0.60), QPointF(s * 0.18, s * 0.60)]))
        painter.drawArc(QRectF(s * 0.48, s * 0.32, s * 0.30, s * 0.36), -60 * 16, 120 * 16)
    elif name == "search":
        painter.drawEllipse(QPointF(s * 0.44, s * 0.43), s * 0.24, s * 0.24)
        painter.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.84, s * 0.84))
    elif name == "chevron":
        painter.drawLine(QPointF(s * 0.36, s * 0.28), QPointF(s * 0.62, s * 0.5))
        painter.drawLine(QPointF(s * 0.62, s * 0.5), QPointF(s * 0.36, s * 0.72))
    elif name == "globe":
        painter.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.34, s * 0.34)
        painter.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.15, s * 0.34)
        painter.drawLine(QPointF(s * 0.16, s * 0.5), QPointF(s * 0.84, s * 0.5))
        painter.drawArc(QRectF(s * 0.18, s * 0.28, s * 0.64, s * 0.44), 20 * 16, 140 * 16)
        painter.drawArc(QRectF(s * 0.18, s * 0.28, s * 0.64, s * 0.44), 200 * 16, 140 * 16)
    elif name == "spark":
        path = QPainterPath(QPointF(s * 0.5, s * 0.08))
        path.cubicTo(s * 0.54, s * 0.38, s * 0.62, s * 0.46, s * 0.92, s * 0.5)
        path.cubicTo(s * 0.62, s * 0.54, s * 0.54, s * 0.62, s * 0.5, s * 0.92)
        path.cubicTo(s * 0.46, s * 0.62, s * 0.38, s * 0.54, s * 0.08, s * 0.5)
        path.cubicTo(s * 0.38, s * 0.46, s * 0.46, s * 0.38, s * 0.5, s * 0.08)
        painter.drawPath(path)
    else:
        painter.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.3, s * 0.3)
    painter.end()
    return QIcon(pixmap)


def app_icon(state: str = "idle", size: int = 128) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(STATE_COLORS.get(state, STATE_COLORS["idle"]))
    glow = QRadialGradient(QPointF(size / 2, size / 2), size / 2)
    glow.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), 70))
    glow.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
    painter.setBrush(glow)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QRectF(0, 0, size, size))
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0, QColor("#31d6ff"))
    gradient.setColorAt(1, QColor("#8b5cf6"))
    painter.setBrush(gradient)
    painter.drawRoundedRect(QRectF(size * 0.17, size * 0.17, size * 0.66, size * 0.66), size * 0.18, size * 0.18)
    pen = QPen(QColor("#06121d"), size * 0.075)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(size * 0.38, size * 0.33))
    path.lineTo(size * 0.38, size * 0.67)
    path.lineTo(size * 0.57, size * 0.67)
    path.cubicTo(size * 0.78, size * 0.67, size * 0.78, size * 0.33, size * 0.57, size * 0.33)
    painter.drawPath(path)
    painter.end()
    return QIcon(pixmap)


def tray_icon(state: str = "idle") -> QIcon:
    return app_icon(state, 64)
