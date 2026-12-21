"""Skydive-style on-screen overlay: own pointer, notes, Pause/Stop controls.

The canvas is click-through (WindowTransparentForInput) so the user can keep
working / take over; a small separate topmost control window holds Pause and
Stop.  The agent loop polls ``paused`` and ``stop_requested``.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)


def _virtual_rect():
    """Union of all QScreen geometries (may start at negative coordinates)."""
    rect = None
    for screen in QGuiApplication.screens():
        geo = screen.geometry()
        rect = geo if rect is None else rect.united(geo)
    if rect is None:
        return QRectF(0, 0, 1920, 1080).toRect()
    return rect


class _Canvas(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.pointer: tuple[int, int] | None = None
        self.notes: list[tuple[int, int, str]] = []
        self.drawings: list[list[tuple[int, int]]] = []
        self.setGeometry(_virtual_rect())

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.pointer is not None:
            x, y = self.pointer
            glow = QColor("#31d6ff")
            glow.setAlpha(90)
            painter.setBrush(glow)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPoint(x, y), 22, 22)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#31d6ff"), 3))
            painter.drawEllipse(QPoint(x, y), 13, 13)
            painter.setPen(QPen(QColor("#ffffff"), 2))
            painter.drawLine(x - 8, y, x + 8, y)
            painter.drawLine(x, y - 8, x, y + 8)
        font = QFont("Segoe UI", 10)
        painter.setFont(font)
        for nx, ny, text in self.notes:
            metrics = painter.fontMetrics()
            box_w = min(max(metrics.horizontalAdvance(text) + 24, 120), 560)
            lines: list[str] = []
            words_all = text.split()
            current = ""
            for word in words_all:
                candidate = (current + " " + word).strip()
                if metrics.horizontalAdvance(candidate) > box_w - 24 and current:
                    lines.append(current)
                    current = word
                else:
                    current = candidate
            if current:
                lines.append(current)
            box_h = 16 + 20 * max(1, len(lines))
            bx = max(8, min(nx + 18, self.width() - box_w - 8))
            by = max(8, min(ny + 18, self.height() - box_h - 8))
            painter.setPen(QPen(QColor("#31d6ff"), 2))
            painter.setBrush(QColor(8, 18, 28, 235))
            painter.drawRoundedRect(bx, by, box_w, box_h, 10, 10)
            painter.setPen(QColor("#eaf7ff"))
            painter.drawLine(nx, ny, bx if bx > nx else bx + box_w, by if by > ny else by + box_h)
            ty = by + 26
            for line in lines:
                painter.drawText(bx + 12, ty, line)
                ty += 20
        for line in self.drawings:
            if len(line) < 2:
                continue
            painter.setPen(QPen(QColor("#ffcf4d"), 3))
            for (x1, y1), (x2, y2) in zip(line, line[1:]):
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
        painter.end()


class _Control(QWidget):
    def __init__(self, overlay: "AgentOverlay") -> None:
        super().__init__()
        self._overlay = overlay
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("AgentControl")
        self.setStyleSheet(
            "#AgentControl { background: #0c1622; border: 1px solid #31d6ff; border-radius: 12px; }"
            " QLabel { color: #eaf7ff; font-family: 'Segoe UI'; font-size: 13px; }"
            " QPushButton { color: #eaf7ff; background: #173247; border: 1px solid #2b5873; "
            "  border-radius: 8px; padding: 6px 12px; font-family: 'Segoe UI'; font-size: 12px; }"
            " QPushButton:hover { background: #21465f; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 12, 8)
        layout.setSpacing(8)
        self.status = QLabel("Агент Dekstor")
        self.status.setMaximumWidth(520)
        self.instruction_edit = QLineEdit()
        self.instruction_edit.setPlaceholderText("Новое указание агенту…")
        self.instruction_edit.setFixedWidth(220)
        self.instruction_edit.setStyleSheet(
            "QLineEdit { color: #eaf7ff; background: #0c1d2b; border: 1px solid #2b5873; "
            "border-radius: 7px; padding: 5px 8px; font-family: 'Segoe UI'; font-size: 12px; }"
        )
        self.instruction_edit.returnPressed.connect(self._submit_instruction)
        self.add_instruction_button = QPushButton("Добавить")
        self.add_instruction_button.clicked.connect(self._submit_instruction)
        self.pause_button = QPushButton("Пауза")
        self.stop_button = QPushButton("Стоп")
        self.pause_button.clicked.connect(self._toggle_pause)
        self.stop_button.clicked.connect(overlay._stop)
        layout.addWidget(self.status)
        layout.addWidget(self.instruction_edit)
        layout.addWidget(self.add_instruction_button)
        layout.addWidget(self.pause_button)
        layout.addWidget(self.stop_button)
        self.adjustSize()

    def _toggle_pause(self) -> None:
        self._overlay.set_paused(not self._overlay.paused, auto=False)

    def _submit_instruction(self) -> None:
        text = self.instruction_edit.text().strip()
        if not text:
            return
        self._overlay.add_instruction(text)
        self.instruction_edit.clear()

    def set_status(self, text: str) -> None:
        self.status.setText(text)
        self.adjustSize()
        self._reposition()

    def set_paused(self, paused: bool) -> None:
        self.pause_button.setText("Продолжить" if paused else "Пауза")

    def _reposition(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.geometry()
        self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 22)


class AgentOverlay:
    """Owns the click-through canvas and the Pause/Stop control window."""

    def __init__(self, task: str = "") -> None:
        self.paused = False
        self.stop_requested = False
        self.pause_auto = False
        self._instructions: list[str] = []
        self._task = task
        self._canvas = _Canvas()
        self._control = _Control(self)
        self._timer = QTimer(self._control)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._reposition)
        self._reposition()
        self._show()

    def _reposition(self) -> None:
        self._canvas.setGeometry(_virtual_rect())
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.geometry()
        self._control.adjustSize()
        self._control.move(geo.x() + (geo.width() - self._control.width()) // 2, geo.y() + 22)

    def _show(self) -> None:
        self._canvas.show()
        self._control.show()
        self._timer.start()

    def hide_for_capture(self) -> None:
        self._canvas.hide()
        self._control.hide()

    def show_after_capture(self) -> None:
        self._canvas.setGeometry(_virtual_rect())
        self._canvas.show()
        self._control.show()

    def set_status(self, text: str) -> None:
        self._control.set_status(text)
        self._reposition()

    def set_cursor(self, x: int, y: int) -> None:
        self._canvas.pointer = (int(x) - self._canvas.x(), int(y) - self._canvas.y())
        self._canvas.update()

    def add_note(self, x: int, y: int, text: str) -> None:
        self._canvas.notes.append(
            (int(x) - self._canvas.x(), int(y) - self._canvas.y(), str(text))
        )
        self._canvas.update()

    def add_drawing(self, points: list[list[int]]) -> None:
        local = [
            (int(p[0]) - self._canvas.x(), int(p[1]) - self._canvas.y())
            for p in points
            if isinstance(p, (list, tuple)) and len(p) >= 2
        ]
        if len(local) >= 2:
            self._canvas.drawings.append(local)
            self._canvas.update()
        self._canvas.update()

    def clear_notes(self) -> None:
        self._canvas.notes.clear()
        self._canvas.drawings.clear()
        self._canvas.update()

    def set_paused(self, paused: bool, reason: str = "", *, auto: bool = False) -> None:
        self.paused = bool(paused)
        self.pause_auto = bool(paused and auto)
        self._control.set_paused(self.paused)
        if reason:
            self.set_status(reason)
        if self.paused:
            self._canvas.pointer = None
            self._canvas.update()

    def add_instruction(self, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        self._instructions.append(text)
        self.set_paused(True, "Указание принято — нажмите «Продолжить»", auto=False)

    def take_instructions(self) -> list[str]:
        items = list(self._instructions)
        self._instructions.clear()
        return items

    def _stop(self) -> None:
        self.stop_requested = True
        self.paused = False
        self.pause_auto = False
        self._control.set_paused(False)
        self.set_status("Останавливаюсь…")

    def close(self) -> None:
        try:
            self._timer.stop()
            self._canvas.close()
            self._control.close()
        except Exception:
            pass
