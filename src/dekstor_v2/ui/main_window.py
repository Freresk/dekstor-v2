"""Dekstor main window: sidebar, pages and window behaviour."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..constants import APP_NAME
from ..core.models import AppState
from ..settings.config import AppConfig
from .chat_page import ChatPage
from .icons import app_icon, make_icon
from .library_pages import CommandsPage, ScenariosPage
from .reactor import ReactorWidget
from .theme import apply_theme
from .widgets import DEFAULT_QUICK_ACTIONS, QUICK_ACTION_DEFS
from .win_effects import apply_window_effects

NAV_BUTTONS = [
    ("chat", "Чат", "chat"),
    ("commands", "Команды", "bolt"),
    ("scenarios", "Сценарии", "scenario"),
]


class MainWindow(QMainWindow):
    submit_text = Signal(str)
    ptt_requested = Signal()
    command_ptt_requested = Signal()
    mic_toggled = Signal(bool)
    settings_requested = Signal()
    clear_chat_requested = Signal()
    run_command_requested = Signal(str)
    run_scenario_requested = Signal(int)
    hidden_to_tray = Signal()
    quit_requested = Signal()
    commands_changed = Signal()
    scenarios_changed = Signal()
    model_changed = Signal(str)
    screen_requested = Signal()

    def __init__(
        self,
        config: AppConfig,
        store,
        command_service,
        scenario_service,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.store = store
        self.command_service = command_service
        self.scenario_service = scenario_service
        self._tray_available = True
        self._quitting = False
        self._current_page = "chat"
        self._fade_animation: QPropertyAnimation | None = None
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon("idle"))
        self.resize(1280, 820)
        self.setMinimumSize(1020, 660)
        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        self.stack.setObjectName("MainStack")
        self.chat_page = ChatPage()
        self.commands_page = CommandsPage(store, command_service)
        self.scenarios_page = ScenariosPage(store, scenario_service)
        self.pages = {
            "chat": self.chat_page,
            "commands": self.commands_page,
            "scenarios": self.scenarios_page,
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        root.addWidget(self.stack, 1)
        self._connect_pages()
        self._shortcuts()
        self.apply_config(config)
        self.set_state(AppState.IDLE.value)
        self.chat_page.chat.fade_in()

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(232)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 18, 14, 16)
        layout.setSpacing(8)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        self.sidebar_reactor = ReactorWidget(size=48)
        brand.addWidget(self.sidebar_reactor)
        text = QVBoxLayout()
        text.setSpacing(0)
        name = QLabel("DEKSTOR")
        name.setObjectName("Brand")
        version = QLabel("V2.2 · WINDOWS ASSISTANT")
        version.setObjectName("BrandSub")
        text.addWidget(name)
        text.addWidget(version)
        brand.addLayout(text, 1)
        layout.addLayout(brand)
        layout.addSpacing(16)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for index, (key, label, icon) in enumerate(NAV_BUTTONS):
            button = QPushButton(label)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.setIcon(make_icon(icon, "#8194ad", 19))
            button.setIconSize(QSize(19, 19))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, page=key: self.show_page(page))
            self.nav_group.addButton(button)
            self.nav_buttons[key] = button
            layout.addWidget(button)
        self.nav_buttons["chat"].setChecked(True)
        layout.addStretch(1)
        mic_card = QFrame()
        mic_card.setProperty("card", True)
        mic_layout = QVBoxLayout(mic_card)
        mic_layout.setContentsMargins(12, 11, 12, 11)
        mic_layout.setSpacing(5)
        mic_title = QLabel("КОМАНДЫ")
        mic_title.setObjectName("BrandSub")
        mic_layout.addWidget(mic_title)
        self.mic_button = QPushButton("Слушать команды")
        self.mic_button.setCheckable(True)
        self.mic_button.setIcon(make_icon("mic", "#31d6ff", 16))
        self.mic_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_button.setToolTip(
            "Включить или выключить прослушивание локальных команд "
            "(wake-word «Декстор» / «Дек»)."
        )
        self.mic_button.toggled.connect(self.mic_toggled.emit)
        mic_layout.addWidget(self.mic_button)
        self.mic_hint = QLabel("Декстор / Дек · выкл")
        self.mic_hint.setObjectName("Small")
        mic_layout.addWidget(self.mic_hint)
        layout.addWidget(mic_card)
        ai_card = QFrame()
        ai_card.setProperty("card", True)
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setContentsMargins(12, 10, 12, 10)
        ai_layout.setSpacing(3)
        ai_title = QLabel("DEEPSEEK")
        ai_title.setObjectName("BrandSub")
        ai_layout.addWidget(ai_title)
        self.ai_status = QLabel("● Не настроен")
        self.ai_status.setObjectName("Small")
        ai_layout.addWidget(self.ai_status)
        layout.addWidget(ai_card)
        bottom = QHBoxLayout()
        self.settings_button = QPushButton("Настройки")
        self.settings_button.setIcon(make_icon("settings", "#8194ad", 17))
        self.settings_button.setProperty("role", "ghost")
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(self.settings_requested.emit)
        bottom.addWidget(self.settings_button, 1)
        layout.addLayout(bottom)
        footer = QLabel(f"v{__version__} · Windows 10/11")
        footer.setObjectName("Small")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(footer)
        return sidebar

    def _connect_pages(self) -> None:
        self.chat_page.send_text.connect(self.submit_text.emit)
        self.chat_page.ptt_pressed.connect(self.ptt_requested.emit)
        self.chat_page.clear_requested.connect(self.clear_chat_requested.emit)
        self.chat_page.model_changed.connect(self.model_changed.emit)
        self.chat_page.quick_action.connect(self._quick_action)
        self.chat_page.screen_requested.connect(self.screen_requested.emit)
        self.commands_page.run_requested.connect(self.run_command_requested.emit)
        self.commands_page.changed.connect(self.commands_changed.emit)
        self.scenarios_page.run_requested.connect(self.run_scenario_requested.emit)
        self.scenarios_page.changed.connect(self.scenarios_changed.emit)

    def _quick_action(self, prompt: str) -> None:
        if prompt == "__new_chat__":
            self.clear_chat_requested.emit()
        elif prompt.startswith("__command__:"):
            try:
                command_id = int(prompt.split(":", 1)[1])
            except ValueError:
                return
            command = self.store.commands.get(command_id)
            if command is not None:
                self.run_command_requested.emit(command.name)
        else:
            self.submit_text.emit(prompt)

    def refresh_quick_actions(self) -> None:
        """Rebuild the right-panel buttons from settings and current commands."""
        configured = list(getattr(self.config.general, "quick_actions", DEFAULT_QUICK_ACTIONS))
        actions: list[dict[str, str]] = []
        for key in configured:
            if key.startswith("command:"):
                try:
                    command_id = int(key.split(":", 1)[1])
                except (ValueError, IndexError):
                    continue
                command = self.store.commands.get(command_id)
                if command is None:
                    continue
                actions.append(
                    {
                        "icon": "play",
                        "text": command.name,
                        "prompt": f"__command__:{command.id}",
                    }
                )
                continue
            definition = next((item for item in QUICK_ACTION_DEFS if item["key"] == key), None)
            if definition is not None:
                actions.append(
                    {
                        "icon": definition["icon"],
                        "text": definition["text"],
                        "prompt": definition["prompt"],
                    }
                )
        self.chat_page.set_quick_actions(actions)

    def _shortcuts(self) -> None:
        self._shortcuts_list = []
        bindings = [
            ("Ctrl+,", self.settings_requested.emit),
            ("Ctrl+1", lambda: self.show_page("chat")),
            ("Ctrl+2", lambda: self.show_page("commands")),
            ("Ctrl+3", lambda: self.show_page("scenarios")),
            ("Ctrl+K", self.focus_chat),
            ("Ctrl+L", self.chat_page.edit.setFocus),
        ]
        for sequence, callback in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(callback)
            self._shortcuts_list.append(shortcut)

    def show_page(self, page: str, fade: bool = True) -> None:
        if page not in self.pages:
            return
        self._current_page = page
        widget = self.pages[page]
        self.stack.setCurrentWidget(widget)
        button = self.nav_buttons.get(page)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        if page == "commands":
            self.commands_page.refresh()
        if page == "scenarios":
            self.scenarios_page.refresh()
        if fade and self.config.general.animations:
            self._fade(widget)

    def _fade(self, widget: QWidget) -> None:
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", widget)
        animation.setDuration(230)
        animation.setStartValue(0.25)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: widget.setGraphicsEffect(None))
        if self._fade_animation is not None:
            self._fade_animation.stop()
        self._fade_animation = animation
        animation.start()

    def apply_config(self, config: AppConfig) -> None:
        self.config = config
        self.close_to_tray = config.general.close_to_tray
        self.minimize_to_tray = config.general.minimize_to_tray
        self.chat_page.set_model(config.ai.model)
        self.chat_page.set_provider(
            getattr(config.ai, "provider", "deepseek"),
            config.ai.model,
            getattr(config.ai, "ollama_model", ""),
        )
        self.chat_page.set_digest_date(getattr(config.connectors, "last_digest_date", ""))
        self.refresh_quick_actions()
        try:
            apply_theme(self._app(), config.general.theme, config.general.accent_color)
        except Exception:
            pass
        self.setWindowIcon(app_icon("idle"))
        if self.isVisible():
            apply_window_effects(self, config.general.theme)

    @staticmethod
    def _app():
        from PySide6.QtWidgets import QApplication

        return QApplication.instance()

    def set_model(self, model: str) -> None:
        self.chat_page.set_model(model)

    def set_state(self, state: str) -> None:
        # The main status/waveform belongs to AI chat only. The command
        # microphone has its own indicator in the sidebar.
        self.chat_page.set_state(state)
        self.sidebar_reactor.set_state(state)

    def set_level(self, level: float) -> None:
        self.chat_page.set_level(level)
        self.sidebar_reactor.set_level(level)

    def set_mic_enabled(self, enabled: bool) -> None:
        self.mic_button.blockSignals(True)
        self.mic_button.setChecked(enabled)
        self.mic_button.setText("Слушаю команды" if enabled else "Слушать команды")
        self.mic_button.blockSignals(False)
        self.mic_hint.setText("● Команды активны" if enabled else "Декстор / Дек · выкл")

    def set_command_listening(self, listening: bool) -> None:
        if not self.mic_button.isChecked() and not listening:
            self.mic_hint.setText("Декстор / Дек · выкл")
            return
        self.mic_hint.setText(
            "● Слушаю команду…" if listening else ("● Команды активны" if self.mic_button.isChecked() else "Декстор / Дек · выкл")
        )

    def set_ai_ready(self, ready: bool) -> None:
        if ready:
            self.ai_status.setText("● Подключён")
            self.ai_status.setStyleSheet("color: #42f5a7;")
        else:
            self.ai_status.setText("● Ключ не задан")
            self.ai_status.setStyleSheet("color: #ffbf5a;")

    def set_tray_available(self, available: bool) -> None:
        self._tray_available = available

    def add_feed(self, text: str, success: bool = True) -> None:
        self.chat_page.add_feed(text, success)

    def add_message(self, role: str, text: str, model: str = ""):
        return self.chat_page.chat.add_message(role, text, model)

    def begin_stream(self, model: str = "") -> None:
        self.chat_page.chat.begin_stream(model)

    def append_delta(self, delta: str) -> None:
        self.chat_page.chat.append_delta(delta)

    def finish_stream(self, text: str | None = None) -> None:
        self.chat_page.chat.finish_stream(text)

    def focus_chat(self) -> None:
        self.show_page("chat")
        self.show_and_raise()
        self.chat_page.edit.setFocus()

    def focus_composer(self) -> None:
        self.show_and_raise()
        self.show_page("chat")
        self.chat_page.edit.setFocus()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_visible(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_and_raise()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._quitting:
            event.accept()
            return
        if self.close_to_tray and self._tray_available:
            event.ignore()
            self.hide()
            self.hidden_to_tray.emit()
            return
        self._quitting = True
        self.quit_requested.emit()
        event.accept()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and getattr(self, "minimize_to_tray", False)
            and self._tray_available
        ):
            self.hide()
        super().changeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_window_effects(self, self.config.general.theme)

    def quit_immediately(self) -> None:
        self._quitting = True
        self.close()
