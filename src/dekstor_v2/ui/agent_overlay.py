"""Skydive-style on-screen overlay: own pointer, notes, drawings, Pause/Stop.

IMPORTANT threading: the V3 Agent loop runs in AsyncRuntime's background
thread.  Qt widgets must be created and modified only in the GUI (main) thread.
The first overlay implementation created widgets from the worker; it "worked"
visually but deadlocked on close — the overlay stayed on screen and the V3
window became «Не отвечает».  Now:

* AgentOverlay (real QWidgets) lives in the main thread.
* AgentOverlayProxy is the worker-thread API; it emits signals to the main
  thread and keeps the tiny shared state (paused/stop/instructions).
* A dispatcher (created in the main thread) builds the overlay on the GUI thread
  when the worker asks for one.
"""

from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QObject, QPoint, QRectF, Qt, QThread, QTimer, Signal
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
            current = ""
            for word in text.split():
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
        self.stop_button.clicked.connect(self._stop)
        layout.addWidget(self.status)
        layout.addWidget(self.instruction_edit)
        layout.addWidget(self.add_instruction_button)
        layout.addWidget(self.pause_button)
        layout.addWidget(self.stop_button)
        self.adjustSize()

    def _toggle_pause(self) -> None:
        self._overlay.user_toggle_pause()

    def _stop(self) -> None:
        self._overlay.user_stop()

    def _submit_instruction(self) -> None:
        text = self.instruction_edit.text().strip()
        if not text:
            return
        self._overlay.user_add_instruction(text)
        self.instruction_edit.clear()

    def set_status(self, text: str) -> None:
        self.status.setText(text)
        self.adjustSize()
        self._reposition()

    def set_paused(self, paused: bool) -> None:
        self.pause_button.setText("Продолжить" if paused else "Пауза")

    def _reposition(self) -> None:
        primary = QApplication.primaryScreen()
        if primary is None:
            return
        geo = primary.geometry()
        self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 22)


class AgentOverlayProxy:
    """Worker-thread API.  All Qt work is emitted as signals to the GUI thread."""

    def __init__(self, overlay: "AgentOverlay") -> None:
        self._overlay = overlay
        self._lock = threading.Lock()
        self.paused = False
        self.stop_requested = False
        self.pause_auto = False
        self._instructions: list[str] = []
        overlay.proxy = self

    def set_status(self, text: str) -> None:
        self._overlay.statusChanged.emit(str(text))

    def set_cursor(self, x: int, y: int) -> None:
        self._overlay.cursorChanged.emit(int(x), int(y))

    def add_note(self, x: int, y: int, text: str) -> None:
        self._overlay.noteAdded.emit(int(x), int(y), str(text))

    def add_drawing(self, points: list[list[int]]) -> None:
        self._overlay.drawingAdded.emit(points)

    def hide_for_capture(self) -> None:
        self._overlay.hideRequested.emit()

    def show_after_capture(self) -> None:
        self._overlay.showRequested.emit()

    def close(self) -> None:
        global _ACTIVE_PROXY
        if _ACTIVE_PROXY is self:
            _ACTIVE_PROXY = None
        self._overlay.closeRequested.emit()

    def request_stop(self) -> None:
        self.stop_requested = True
        self.paused = False
        self.pause_auto = False

    def set_paused(self, paused: bool, reason: str = "", *, auto: bool = False) -> None:
        self.paused = bool(paused)
        self.pause_auto = bool(paused and auto)
        self._overlay.pausedVisual.emit(self.paused)
        if reason:
            self.set_status(reason)

    def add_instruction(self, text: str) -> None:
        text = str(text or "").strip()
        if not text:
            return
        with self._lock:
            self._instructions.append(text)
        self.paused = True
        self.pause_auto = False
        self._overlay.pausedVisual.emit(True)
        self.set_status("Указание принято — нажмите «Продолжить»")

    def take_instructions(self) -> list[str]:
        with self._lock:
            items = list(self._instructions)
            self._instructions.clear()
        return items


class AgentOverlay(QObject):
    """Real main-thread overlay (canvas + Pause/Stop control)."""

    statusChanged = Signal(str)
    cursorChanged = Signal(int, int)
    noteAdded = Signal(int, int, str)
    drawingAdded = Signal(object)
    hideRequested = Signal()
    showRequested = Signal()
    closeRequested = Signal()
    pausedVisual = Signal(bool)

    def __init__(self, task: str = "") -> None:
        super().__init__()
        self.proxy: AgentOverlayProxy | None = None
        self._task = task
        self._canvas = _Canvas()
        self._control = _Control(self)
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._reposition)
        self.statusChanged.connect(self._on_status)
        self.cursorChanged.connect(self._on_cursor)
        self.noteAdded.connect(self._on_note)
        self.drawingAdded.connect(self._on_drawing)
        self.hideRequested.connect(self._on_hide)
        self.showRequested.connect(self._on_show)
        self.closeRequested.connect(self._on_close)
        self.pausedVisual.connect(self._on_paused_visual)
        self._reposition()
        self._show()

    # ---- UI-thread slots ----
    def _on_status(self, text: str) -> None:
        self._control.set_status(text)
        self._reposition()

    def _on_cursor(self, x: int, y: int) -> None:
        self._canvas.pointer = (x - self._canvas.x(), y - self._canvas.y())
        self._canvas.update()

    def _on_note(self, x: int, y: int, text: str) -> None:
        self._canvas.notes.append((x - self._canvas.x(), y - self._canvas.y(), text))
        self._canvas.update()

    def _on_drawing(self, points: Any) -> None:
        local = [
            (int(p[0]) - self._canvas.x(), int(p[1]) - self._canvas.y())
            for p in (points or [])
            if isinstance(p, (list, tuple)) and len(p) >= 2
        ]
        if len(local) >= 2:
            self._canvas.drawings.append(local)
            self._canvas.update()

    def _on_hide(self) -> None:
        self._canvas.hide()
        self._control.hide()

    def _on_show(self) -> None:
        self._canvas.setGeometry(_virtual_rect())
        self._canvas.show()
        self._control.show()

    def _on_paused_visual(self, paused: bool) -> None:
        self._control.set_paused(paused)
        if paused:
            self._canvas.pointer = None
            self._canvas.update()

    def _on_close(self) -> None:
        try:
            self._timer.stop()
            self._canvas.close()
            self._control.close()
            self._canvas.deleteLater()
            self._control.deleteLater()
            self.deleteLater()
        except Exception:
            pass

    # ---- buttons (GUI thread) ----
    def user_toggle_pause(self) -> None:
        proxy = self.proxy
        if proxy is None:
            return
        new_state = not proxy.paused
        proxy.paused = new_state
        proxy.pause_auto = False
        self.pausedVisual.emit(new_state)
        self._control.set_status("Пауза — нажмите «Продолжить» или «Стоп»" if new_state else "Продолжаю…")

    def user_stop(self) -> None:
        proxy = self.proxy
        if proxy is not None:
            proxy.stop_requested = True
            proxy.paused = False
            proxy.pause_auto = False
        self.pausedVisual.emit(False)
        self._control.set_status("Останавливаюсь…")

    def user_add_instruction(self, text: str) -> None:
        proxy = self.proxy
        if proxy is None:
            return
        proxy.add_instruction(text)
        self._control.set_status("Указание принято — нажмите «Продолжить»")

    def _reposition(self) -> None:
        self._canvas.setGeometry(_virtual_rect())
        primary = QApplication.primaryScreen()
        if primary is None:
            return
        geo = primary.geometry()
        self._control.adjustSize()
        self._control.move(geo.x() + (geo.width() - self._control.width()) // 2, geo.y() + 22)

    def _show(self) -> None:
        self._canvas.show()
        self._control.show()
        self._timer.start()


class _OverlayDispatcher(QObject):
    """Created in the GUI thread; builds overlays there for the worker."""

    createRequested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.createRequested.connect(self._create, Qt.ConnectionType.QueuedConnection)
        self._event = threading.Event()
        self._result: AgentOverlayProxy | None = None

    def _create(self, task: str) -> None:
        try:
            overlay = AgentOverlay(task=task)
            self._result = AgentOverlayProxy(overlay)
        except Exception:
            self._result = None
        finally:
            self._event.set()

    def create(self, task: str) -> AgentOverlayProxy | None:
        app = QApplication.instance()
        if app is None:
            return None
        if QThread.currentThread() is app.thread():
            # Tests/offscreen: called on the GUI thread directly.
            try:
                overlay = AgentOverlay(task=task)
                return AgentOverlayProxy(overlay)
            except Exception:
                return None
        self._event.clear()
        self._result = None
        self.createRequested.emit(task)
        if not self._event.wait(8.0):
            return None
        return self._result


_DISPATCHER: _OverlayDispatcher | None = None
_ACTIVE_PROXY: AgentOverlayProxy | None = None


def install_overlay_dispatcher() -> None:
    """Call once from the GUI thread at app startup."""
    global _DISPATCHER
    if QApplication.instance() is None:
        return
    if _DISPATCHER is None:
        _DISPATCHER = _OverlayDispatcher()


def create_agent_overlay(task: str) -> AgentOverlayProxy | None:
    """Worker-thread safe: create the overlay on the GUI thread."""
    global _ACTIVE_PROXY
    if _DISPATCHER is None:
        return None
    proxy = _DISPATCHER.create(task)
    if proxy is not None:
        _ACTIVE_PROXY = proxy
    return proxy


def request_active_overlay_stop() -> bool:
    """Ask the currently running Agent overlay to stop (GUI/worker/remote thread)."""
    proxy = _ACTIVE_PROXY
    if proxy is None:
        return False
    try:
        proxy.request_stop()
        return True
    except Exception:
        return False
