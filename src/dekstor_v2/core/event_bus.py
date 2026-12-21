"""Qt-signal based event bus. Signals are safe to emit from worker threads."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class EventBus(QObject):
    """The single communication hub between services and UI widgets."""

    state_changed = Signal(str)
    command_started = Signal(str)
    command_finished = Signal(object)
    assistant_message = Signal(str, str)  # role, text
    chat_delta = Signal(str)
    chat_reasoning = Signal(str)
    chat_finished = Signal(str)
    transcript = Signal(str)
    voice_level = Signal(float)
    wake_detected = Signal()
    notification = Signal(str, str)  # title, message
    error = Signal(str)
    info = Signal(str)
    history_changed = Signal()
    commands_changed = Signal()
    scenarios_changed = Signal()
    settings_changed = Signal()
    microphone_changed = Signal(bool)
    open_settings_requested = Signal()
    open_commands_requested = Signal()
    open_scenarios_requested = Signal()
    restart_requested = Signal()
    quit_requested = Signal()
