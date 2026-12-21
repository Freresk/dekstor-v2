"""System tray icon and its context menu."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..constants import APP_NAME
from ..core.models import AppState
from .icons import tray_icon


class TrayIcon(QSystemTrayIcon):
    show_requested = Signal()
    chat_requested = Signal()
    toggle_mic_requested = Signal()
    settings_requested = Signal()
    listen_requested = Signal()
    command_listen_requested = Signal()
    agent_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(tray_icon("idle"), parent)
        self.setToolTip(f"{APP_NAME} — готов")
        self.menu = QMenu()
        self.open_action = self.menu.addAction("Открыть Dekstor")
        self.open_action.triggered.connect(self.show_requested.emit)
        self.chat_action = self.menu.addAction("Отправить в чат")
        self.chat_action.triggered.connect(self.chat_requested.emit)
        self.listen_action = self.menu.addAction("Голосовой вопрос ИИ")
        self.listen_action.triggered.connect(self.listen_requested.emit)
        self.agent_action = self.menu.addAction("Агент (Skydive)")
        self.agent_action.triggered.connect(self.agent_requested.emit)
        self.mic_action = self.menu.addAction("Командный микрофон")
        self.mic_action.setCheckable(True)
        self.mic_action.toggled.connect(self.toggle_mic_requested.emit)
        self.menu.addSeparator()
        self.settings_action = self.menu.addAction("Настройки")
        self.settings_action.triggered.connect(self.settings_requested.emit)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("Выход")
        self.quit_action.triggered.connect(self.quit_requested.emit)
        self.setContextMenu(self.menu)
        self.activated.connect(self._activated)

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in {
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        }:
            self.show_requested.emit()

    def set_state(self, state: str) -> None:
        self.setIcon(tray_icon(state))
        labels = {
            AppState.IDLE.value: "готов",
            AppState.LISTENING.value: "слушаю",
            AppState.THINKING.value: "думаю",
            AppState.SPEAKING.value: "говорю",
            AppState.ERROR.value: "ошибка",
        }
        self.setToolTip(f"{APP_NAME} — {labels.get(state, state)}")

    def set_microphone(self, enabled: bool) -> None:
        self.mic_action.blockSignals(True)
        self.mic_action.setChecked(enabled)
        self.mic_action.setText("Командный микрофон: вкл" if enabled else "Командный микрофон: выкл")
        self.mic_action.blockSignals(False)

    def notify(self, title: str, message: str) -> None:
        self.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 5000)
