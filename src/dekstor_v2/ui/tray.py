"""System tray icon and its context menu."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..constants import APP_NAME
from ..core.models import AppState
from .icons import tray_icon

log = logging.getLogger(__name__)


def promote_windows_tray_icon() -> bool:
    """Ask Windows 11 to show this app's icon in the visible tray area.

    Windows 11 puts new tray icons into the hidden overflow by default.  The
    NotifyIconSettings entry for this executable can be marked IsPromoted=1;
    then a tray icon re-add shows it next to the clock.  Only the current
    user's HKCU key is touched, and only for our own executable path.
    """
    if sys.platform != "win32":
        return False
    try:
        import winreg

        exe = str(Path(sys.executable).resolve()).casefold()
        root = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings",
            0, winreg.KEY_READ | winreg.KEY_WRITE,
        )
    except Exception as exc:
        log.debug("Tray promotion: NotifyIconSettings unavailable: %s", exc)
        return False
    changed = False
    try:
        index = 0
        while True:
            try:
                sub = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | winreg.KEY_WRITE) as child:
                    try:
                        path, _ = winreg.QueryValueEx(child, "ExecutablePath")
                    except OSError:
                        continue
                    if str(path or "").casefold() != exe:
                        continue
                    try:
                        flag, _ = winreg.QueryValueEx(child, "IsPromoted")
                    except OSError:
                        flag = 0
                    if int(flag or 0) != 1:
                        winreg.SetValueEx(child, "IsPromoted", 0, winreg.REG_DWORD, 1)
                        changed = True
                        log.info("Tray icon promoted in NotifyIconSettings: %s", sub)
            except Exception as exc:
                log.debug("Tray promotion entry skipped: %s", exc)
                continue
    finally:
        winreg.CloseKey(root)
    return changed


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
        self.promote_action = self.menu.addAction("Закрепить иконку в трее")
        self.promote_action.triggered.connect(self.ensure_promoted)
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

    def ensure_promoted(self) -> None:
        """Make the tray icon visible in Windows 11 (promote + re-add)."""
        try:
            changed = promote_windows_tray_icon() or bool(getattr(self, "_promoted_once", False))
        except Exception as exc:
            log.debug("Tray promotion failed: %s", exc)
            changed = False
        if not changed:
            return
        self._promoted_once = True
        # Re-adding the icon makes Explorer re-read IsPromoted immediately.
        self.hide()
        QTimer.singleShot(350, self.show)
