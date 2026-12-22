"""Full settings window with General / Voice / AI / Integrations / Privacy / About."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..constants import GITHUB_RELEASES_URL, KEYRING_REMOTE_VK_TOKEN, PROJECT_URL, VERSION
from ..core.models import AppEntry, SiteEntry
from ..integrations.ai_chat import DeepSeekClient, OllamaClient
from ..integrations.connectors import ConnectorService
from ..integrations.updater import UpdateService
from .connector_dialogs import EmailAccountDialog
from ..settings.config import AppConfig
from ..settings.secrets import MemorySecretStore, SecretStorageError
from .icons import make_icon
from .widgets import (
    DEFAULT_QUICK_ACTIONS,
    QUICK_ACTION_DEFS,
    ghost_button,
    primary_button,
)

log = logging.getLogger(__name__)


def _scrollable(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setObjectName("SettingsScroll")
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    return area


def _section(title: str, description: str = "") -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    widget.setObjectName("SettingsPage")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(2, 2, 12, 12)
    layout.setSpacing(12)
    heading = QLabel(title)
    heading.setObjectName("Title")
    layout.addWidget(heading)
    if description:
        subtitle = QLabel(description)
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
    return widget, layout


def _parse_nonnegative_int(raw: str, label: str) -> int:
    value = (raw or "").strip()
    if not value:
        return 0
    if not value.isdigit():
        raise ValueError(f"{label} должен быть неотрицательным целым числом.")
    return int(value)


class SettingsDialog(QDialog):
    ai_test_finished = Signal(bool, str)
    connection_test_finished = Signal(bool, str)
    ollama_models_ready = Signal(bool, list, str)
    update_check_finished = Signal(bool, str, str)
    mic_test_finished = Signal(str)
    mic_calibrated = Signal(int, str)
    delete_all_requested = Signal()
    clear_chat_requested = Signal()
    apps_changed = Signal()
    open_commands_requested = Signal()
    open_scenarios_requested = Signal()

    def __init__(
        self,
        config: AppConfig,
        secret_store,
        stt,
        tts,
        app_manager,
        config_store,
        autostart,
        runtime,
        store=None,
        parent: QWidget | None = None,
        journal_provider=None,
        remote_pairing_code=None,
        remote_status=None,
    ) -> None:
        super().__init__(parent)
        self._remote_pairing_code = remote_pairing_code
        self._remote_status = remote_status
        self._remote_token_saved = False
        self.setWindowTitle("Настройки Dekstor")
        self.resize(1260, 820)
        self.setMinimumSize(1060, 700)
        self.config = config
        self.secret_store = secret_store
        self.stt = stt
        self.tts = tts
        self.app_manager = app_manager
        self.config_store = config_store
        self.autostart = autostart
        self.runtime = runtime
        self.store = store
        self._journal_provider = journal_provider
        self.result_config: AppConfig | None = None
        self._initial_key = ""
        try:
            self._initial_key = secret_store.get_api_key() or ""
        except Exception:
            self._initial_key = ""
        self._accent = config.general.accent_color
        self.connectors = ConnectorService(lambda: self.config, secret_store)
        self._email_accounts: list[dict[str, Any]] = []
        self._last_digest_date = ""
        self._steam_key_saved = False
        self.connection_test_finished.connect(self._on_connection_test_finished)
        try:
            self.tts.engine_used.connect(self._on_tts_engine_used)
        except Exception:
            pass
        self.ai_test_finished.connect(self._on_ai_test_finished)
        self.ollama_models_ready.connect(self._on_ollama_models_ready)
        self.update_check_finished.connect(self._on_update_check_finished)
        self.mic_test_finished.connect(self._on_mic_test_finished)
        self.mic_calibrated.connect(self._on_mic_calibrated)
        self._build()
        self._load(config)

    def _build(self) -> None:
        self.setObjectName("SettingsDialog")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        header = QFrame()
        header.setObjectName("SettingsHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(26, 16, 26, 14)
        header_layout.setSpacing(2)
        heading = QLabel("Настройки Dekstor")
        heading.setObjectName("SettingsHeading")
        subtitle = QLabel("Внешний вид, голос, ИИ, подключения и безопасность")
        subtitle.setObjectName("Muted")
        header_layout.addWidget(heading)
        header_layout.addWidget(subtitle)
        root.addWidget(header)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setFixedWidth(230)
        self.nav.setObjectName("SettingsNav")
        self.stack = QStackedWidget()
        self._pages: list[tuple[str, QWidget]] = []
        self._build_general()
        self._build_voice()
        self._build_ai()
        self._build_operator()
        self._build_remote()
        self._build_connections()
        self._build_automation()
        self._build_journal_privacy()
        self._build_integrations()
        self._build_about()
        for index, (name, page) in enumerate(self._pages):
            self.nav.addItem(name)
            self.stack.addWidget(page)
        # Wheel over sliders/spinboxes/combos scrolls the settings page instead
        # of changing values by accident. Ctrl+wheel still edits the control.
        for widget_type in (QSlider, QSpinBox, QDoubleSpinBox, QComboBox):
            for widget in self.findChildren(widget_type):
                widget.installEventFilter(self)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(20, 10, 20, 14)
        self.status_label = QLabel("")
        self.status_label.setObjectName("Small")
        footer.addWidget(self.status_label)
        footer.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("role", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        footer.addWidget(buttons)
        root.addLayout(footer)
        self.nav.setCurrentRow(0)

    def _add_page(self, name: str, page: QWidget) -> None:
        self._pages.append((name, page))

    # ------------------------------------------------------------------
    # General
    # ------------------------------------------------------------------
    def _build_general(self) -> None:
        page, layout = _section("Общие", "Внешний вид, автозапуск, трей и глобальные горячие клавиши.")
        form = QFormLayout()
        form.setSpacing(10)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Тёмная (Jarvis)", "dark")
        self.theme_combo.addItem("Светлая", "light")
        self.theme_combo.addItem("Системная", "system")
        form.addRow("Тема", self.theme_combo)
        accent_row = QHBoxLayout()
        self.accent_button = QPushButton()
        self.accent_button.setFixedSize(54, 28)
        self.accent_button.setToolTip("Выбрать акцентный цвет")
        self.accent_button.clicked.connect(self._choose_accent)
        accent_row.addWidget(self.accent_button)
        accent_row.addWidget(QLabel("Акцентный цвет интерфейса"))
        accent_row.addStretch(1)
        form.addRow("Акцент", accent_row)
        self.language_combo = QComboBox()
        self.language_combo.addItem("Русский", "ru")
        self.language_combo.addItem("English (экспериментально)", "en")
        form.addRow("Язык", self.language_combo)
        self.autostart_check = QCheckBox("Запускать Dekstor при старте Windows")
        form.addRow("", self.autostart_check)
        self.autostart_status = QLabel("")
        self.autostart_status.setObjectName("Small")
        form.addRow("", self.autostart_status)
        self.close_tray_check = QCheckBox("Закрывать окно в трей")
        self.minimize_tray_check = QCheckBox("Сворачивать в трей")
        self.start_minimized_check = QCheckBox("Запускать свёрнутым в трей")
        self.animations_check = QCheckBox("Анимации интерфейса")
        self.confirm_check = QCheckBox("Подтверждать опасные действия")
        self.confirm_check.setToolTip(
            "Подтверждение только для действий, которые могут закрыть окно/приложение, изменить или удалить что-то в системе, "
            "выключить/перезагрузить/заблокировать компьютер или оплатить. Обычные клики, ввод текста, отправка сообщений "
            "и открытие приложений выполняются сразу."
        )
        self.notify_check = QCheckBox("Показывать уведомления Windows")
        self.updates_check = QCheckBox("Проверять обновления при запуске")
        for widget in (
            self.close_tray_check,
            self.minimize_tray_check,
            self.start_minimized_check,
            self.animations_check,
            self.confirm_check,
            self.notify_check,
            self.updates_check,
        ):
            form.addRow("", widget)
        layout.addLayout(form)
        hotkey_group = QGroupBox("Глобальные горячие клавиши")
        hotkey_form = QFormLayout(hotkey_group)
        self.ptt_hotkey = QLineEdit()
        self.ptt_hotkey.setPlaceholderText("ctrl+alt+d")
        self.command_hotkey = QLineEdit()
        self.command_hotkey.setPlaceholderText("ctrl+alt+c")
        self.window_hotkey = QLineEdit()
        self.window_hotkey.setPlaceholderText("ctrl+alt+space")
        self.voice_hotkey = QLineEdit()
        self.voice_hotkey.setPlaceholderText("ctrl+alt+m")
        hotkey_form.addRow("Вопрос ИИ голосом", self.ptt_hotkey)
        hotkey_form.addRow("Команда голосом (без wake-word)", self.command_hotkey)
        hotkey_form.addRow("Показать окно", self.window_hotkey)
        hotkey_form.addRow("Командный микрофон вкл/выкл", self.voice_hotkey)
        note = QLabel("Формат: ctrl+alt+клавиша. Горячие клавиши работают глобально в Windows.")
        note.setObjectName("Small")
        note.setWordWrap(True)
        hotkey_form.addRow("", note)
        layout.addWidget(hotkey_group)
        scroll_note = QLabel(
            "Прокрутка колесом мыши над ползунками и списками теперь листает страницу "
            "и не меняет значения случайно. Чтобы изменить ползунок колесом, удерживайте Ctrl "
            "или перетащите его мышью."
        )
        scroll_note.setObjectName("Small")
        scroll_note.setWordWrap(True)
        layout.addWidget(scroll_note)
        self._append_quick_actions(layout)
        layout.addStretch(1)
        self._add_page("Общие", _scrollable(page))

    def _choose_accent(self) -> None:
        color = QColorDialog.getColor(QColor(self._accent), self, "Акцентный цвет")
        if color.isValid():
            self._accent = color.name()
            self._update_accent_button()

    def _update_accent_button(self) -> None:
        self.accent_button.setStyleSheet(
            f"QPushButton {{ background: {self._accent}; border: none; border-radius: 8px; }}"
        )
        self.accent_button.setText("")

    # ------------------------------------------------------------------
    # Voice
    # ------------------------------------------------------------------
    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(
            watched, (QSlider, QSpinBox, QDoubleSpinBox, QComboBox)
        ):
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return super().eventFilter(watched, event)
            parent = watched.parent()
            scroll = None
            while parent is not None:
                if isinstance(parent, QScrollArea):
                    scroll = parent
                    break
                parent = parent.parent()
            if scroll is not None:
                bar = scroll.verticalScrollBar()
                delta = event.pixelDelta().y() or int(event.angleDelta().y() / 2)
                bar.setValue(bar.value() - int(delta))
                event.accept()
                return True
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    def _append_quick_actions(self, layout: QVBoxLayout) -> None:
        layout.addSpacing(14)
        title = QLabel("Быстрые действия на главном экране")
        title.setObjectName("Subtitle")
        layout.addWidget(title)
        info = QLabel(
            "Отметьте команды для блока «Быстрые действия» на главном экране; порядок задаётся стрелками. "
            "Можно выбрать встроенные и свои команды. «Сводка дня» остаётся в отдельной карточке."
        )
        info.setObjectName("Muted")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.quick_actions_list = QListWidget()
        self.quick_actions_list.setObjectName("QuickActionsList")
        self.quick_actions_list.setMinimumHeight(330)
        self.quick_actions_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.quick_actions_list)
        buttons = QHBoxLayout()
        for text, icon, slot in (
            ("Выше", "chevron", lambda: self._move_quick_action(-1)),
            ("Ниже", "chevron", lambda: self._move_quick_action(1)),
            ("Сбросить", "refresh", self._reset_quick_actions),
        ):
            button = ghost_button(text, icon)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        hint = QLabel(
            "Если отметки убрать полностью, блок на главном экране покажет подсказку "
            "«Выберите действия в настройках». Пустые и удалённые команды автоматически "
            "исчезают из блока при изменении списка команд."
        )
        hint.setObjectName("Small")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _refresh_quick_actions_list(self, selected: list[str] | None = None) -> None:
        selected = list(selected or [])
        options: list[dict[str, str]] = [
            {
                "key": item["key"],
                "label": f"{item['text']} — {item['description']}",
            }
            for item in QUICK_ACTION_DEFS
        ]
        if self.store is not None:
            try:
                commands = self.store.commands.list()
            except Exception:
                commands = []
            for command in commands:
                key = f"command:{command.id}"
                options.append(
                    {
                        "key": key,
                        "label": f"{command.name} — моя команда",
                    }
                )
        by_key = {item["key"]: item for item in options}
        ordered_keys = [key for key in selected if key in by_key]
        ordered_keys += [item["key"] for item in options if item["key"] not in ordered_keys]
        self.quick_actions_list.clear()
        for key in ordered_keys:
            item = QListWidgetItem(by_key[key]["label"])
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            item.setCheckState(
                Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked
            )
            self.quick_actions_list.addItem(item)

    def _move_quick_action(self, delta: int) -> None:
        row = self.quick_actions_list.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= self.quick_actions_list.count():
            return
        item = self.quick_actions_list.takeItem(row)
        if item is None:
            return
        self.quick_actions_list.insertItem(target, item)
        self.quick_actions_list.setCurrentRow(target)

    def _reset_quick_actions(self) -> None:
        self._refresh_quick_actions_list(list(DEFAULT_QUICK_ACTIONS))

    def _build_voice(self) -> None:
        page, layout = _section("Голос", "Микрофон, wake-word, распознавание Vosk и синтез речи.")
        form = QFormLayout()
        form.setSpacing(9)
        device_row = QHBoxLayout()
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(280)
        device_row.addWidget(self.device_combo, 1)
        self.refresh_devices_button = ghost_button("Обновить", "refresh")
        self.refresh_devices_button.clicked.connect(self._refresh_devices)
        device_row.addWidget(self.refresh_devices_button)
        form.addRow("Микрофон", device_row)
        sens_row = QHBoxLayout()
        self.sensitivity = QSlider(Qt.Orientation.Horizontal)
        self.sensitivity.setRange(0, 100)
        self.sensitivity_label = QLabel("55%")
        self.sensitivity.valueChanged.connect(lambda value: self.sensitivity_label.setText(f"{value}%"))
        sens_row.addWidget(self.sensitivity, 1)
        sens_row.addWidget(self.sensitivity_label)
        form.addRow("Чувствительность", sens_row)
        self.auto_gain_check = QCheckBox("Автоматически усиливать тихую речь (AGC)")
        self.auto_gain_check.setToolTip(
            "Плавно усиливает тихий микрофон перед распознаванием Vosk. Не влияет на громкость системы."
        )
        form.addRow("", self.auto_gain_check)
        mic_test_row = QHBoxLayout()
        self.mic_test_button = ghost_button("Проверить микрофон", "mic")
        self.mic_test_button.setToolTip("Записать 5 секунд и показать, что услышал Vosk. Используются сохранённые настройки.")
        self.mic_test_button.clicked.connect(self._test_microphone)
        self.calibrate_button = ghost_button("Калибровать", "refresh")
        self.calibrate_button.setToolTip("Измерить шум микрофона и подобрать чувствительность.")
        self.calibrate_button.clicked.connect(self._calibrate_microphone)
        self.mic_test_status = QLabel("")
        self.mic_test_status.setObjectName("Small")
        self.mic_test_status.setWordWrap(True)
        mic_test_row.addWidget(self.mic_test_button)
        mic_test_row.addWidget(self.calibrate_button)
        mic_test_row.addWidget(self.mic_test_status, 1)
        form.addRow("Проверка", mic_test_row)
        self.wake_check = QCheckBox("Активировать по wake-word")
        form.addRow("", self.wake_check)
        self.barge_in_check = QCheckBox("Прерывать озвучку голосом (barge-in)")
        self.barge_in_check.setToolTip(
            "Останавливать ответ, когда вы начинаете говорить. Лучше работает в гарнитуре: "
            "микрофон может слышать динамики."
        )
        form.addRow("", self.barge_in_check)
        self.wake_words = QLineEdit()
        self.wake_words.setPlaceholderText("декстор, дек")
        form.addRow("Слова активации", self.wake_words)
        model_row = QHBoxLayout()
        self.model_status = QLabel("")
        self.model_status.setObjectName("Small")
        self.model_status.setWordWrap(True)
        model_row.addWidget(self.model_status, 1)
        self.model_button = ghost_button("Где скачать?", "download")
        self.model_button.clicked.connect(self.stt.open_model_page)
        model_row.addWidget(self.model_button)
        form.addRow("Модель Vosk", model_row)
        path_row = QHBoxLayout()
        self.stt_path_edit = QLineEdit()
        self.stt_path_edit.setPlaceholderText("Пусто = автопоиск в папке установки и %APPDATA%\\DekstorV2\\models")
        path_row.addWidget(self.stt_path_edit, 1)
        self.stt_path_button = ghost_button("Выбрать", "download")
        self.stt_path_button.clicked.connect(self._browse_stt_model)
        path_row.addWidget(self.stt_path_button)
        form.addRow("Путь к модели", path_row)
        layout.addLayout(form)

        self.tts_group = QGroupBox("Синтез речи")
        tts_group = self.tts_group
        tts_form = QFormLayout(tts_group)
        self.tts_enabled_check = QCheckBox("Озвучивание включено (ответы и подтверждения)")
        self.tts_enabled_check.setToolTip(
            "Снимите галочку, чтобы полностью отключить голос приложения. Текст и уведомления продолжат работать."
        )
        tts_form.addRow("", self.tts_enabled_check)
        self.tts_engine = QComboBox()
        self.tts_engine.addItem("SAPI5 — системные голоса Windows", "sapi5")
        self.tts_engine.addItem("Edge-TTS — онлайн, нейроголоса", "edge")
        self.tts_engine.addItem("Silero — оффлайн (нужен torch)", "silero")
        self.tts_engine.addItem("Piper — локально, без интернета", "piper")
        self.tts_engine.currentIndexChanged.connect(self._refresh_voices)
        tts_form.addRow("Движок", self.tts_engine)
        self.tts_gender = QComboBox()
        self.tts_gender.addItem("Женский", "female")
        self.tts_gender.addItem("Мужской", "male")
        self.tts_gender.addItem("Авто", "auto")
        self.tts_gender.currentIndexChanged.connect(self._apply_gender_voice)
        self.tts_engine.currentIndexChanged.connect(self._apply_gender_voice)
        tts_form.addRow("Тембр голоса", self.tts_gender)
        voice_row = QHBoxLayout()
        self.tts_voice = QComboBox()
        self.tts_voice.setEditable(True)
        voice_row.addWidget(self.tts_voice, 1)
        self.voice_test_button = ghost_button("Проверить", "volume")
        self.voice_test_button.clicked.connect(self._test_voice)
        voice_row.addWidget(self.voice_test_button)
        tts_form.addRow("Голос", voice_row)
        rate_row = QHBoxLayout()
        self.tts_rate = QSlider(Qt.Orientation.Horizontal)
        self.tts_rate.setRange(-10, 10)
        self.tts_rate_label = QLabel("0")
        self.tts_rate.valueChanged.connect(lambda value: self.tts_rate_label.setText(str(value)))
        rate_row.addWidget(self.tts_rate, 1)
        rate_row.addWidget(self.tts_rate_label)
        tts_form.addRow("Скорость", rate_row)
        vol_row = QHBoxLayout()
        self.tts_volume = QSlider(Qt.Orientation.Horizontal)
        self.tts_volume.setRange(0, 100)
        self.tts_volume_label = QLabel("100%")
        self.tts_volume.valueChanged.connect(lambda value: self.tts_volume_label.setText(f"{value}%"))
        vol_row.addWidget(self.tts_volume, 1)
        vol_row.addWidget(self.tts_volume_label)
        tts_form.addRow("Громкость", vol_row)
        pitch_row = QHBoxLayout()
        self.tts_pitch = QSlider(Qt.Orientation.Horizontal)
        self.tts_pitch.setRange(-10, 10)
        self.tts_pitch_label = QLabel("0")
        self.tts_pitch.valueChanged.connect(lambda value: self.tts_pitch_label.setText(str(value)))
        pitch_row.addWidget(self.tts_pitch, 1)
        pitch_row.addWidget(self.tts_pitch_label)
        tts_form.addRow("Высота тона", pitch_row)
        tts_form.addRow("", QLabel("Если голос выключен, подтверждения и ответы остаются только текстом."))
        self.speak_ai_check = QCheckBox("Озвучивать ответы ИИ")
        self.speak_confirm_check = QCheckBox("Озвучивать подтверждения действий")
        tts_form.addRow("", self.speak_ai_check)
        tts_form.addRow("", self.speak_confirm_check)
        layout.addWidget(tts_group)
        piper_group = QGroupBox("Piper — локальный голос")
        piper_layout = QVBoxLayout(piper_group)
        piper_note = QLabel(
            "Piper работает офлайн и не требует интернета/аккаунта. В установщике уже есть "
            "piper.exe и голос ru_RU-irina-medium. Дополнительные голоса: скачайте .onnx и "
            ".onnx.json из <a href='https://huggingface.co/rhasspy/piper-voices'>rhasspy/piper-voices</a> "
            "и положите в папку <code>piper\\voices</code> рядом с приложением. "
            "Piper.exe: <a href='https://github.com/rhasspy/piper/releases'>github.com/rhasspy/piper/releases</a>. "
            "Для старых сборок Piper конфиг голоса автоматически очищается от лишних IPA-символов."
        )
        piper_note.setOpenExternalLinks(True)
        piper_note.setWordWrap(True)
        piper_note.setObjectName("Small")
        piper_layout.addWidget(piper_note)
        piper_form = QFormLayout()
        exe_row = QHBoxLayout()
        self.piper_exe = QLineEdit()
        self.piper_exe.setPlaceholderText("Пусто = piper\\piper.exe в папке установки")
        exe_row.addWidget(self.piper_exe, 1)
        exe_button = ghost_button("Выбрать", "download")
        exe_button.clicked.connect(self._browse_piper_exe)
        exe_row.addWidget(exe_button)
        piper_form.addRow("piper.exe", exe_row)
        model_row = QHBoxLayout()
        self.piper_model = QLineEdit()
        self.piper_model.setPlaceholderText("Пусто = первый голос из piper\\voices")
        model_row.addWidget(self.piper_model, 1)
        model_button = ghost_button("Выбрать", "download")
        model_button.clicked.connect(self._browse_piper_model)
        model_row.addWidget(model_button)
        piper_form.addRow("Голос .onnx", model_row)
        piper_layout.addLayout(piper_form)
        layout.addWidget(piper_group)
        custom_group = QGroupBox("Кастомные фразы")
        custom_layout = QVBoxLayout(custom_group)
        custom_note = QLabel(
            "Если произнесённая фраза совпадёт с текстом в таблице, Dekstor проиграет ваш WAV вместо синтеза."
        )
        custom_note.setObjectName("Small")
        custom_note.setWordWrap(True)
        custom_layout.addWidget(custom_note)
        self.custom_phrases_table = QTableWidget(0, 2)
        self.custom_phrases_table.setHorizontalHeaderLabels(["Фраза", "WAV-файл"])
        self.custom_phrases_table.horizontalHeader().setStretchLastSection(True)
        self.custom_phrases_table.verticalHeader().setVisible(False)
        self.custom_phrases_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.custom_phrases_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.custom_phrases_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.custom_phrases_table.setMaximumHeight(130)
        self.custom_phrases_table.itemDoubleClicked.connect(lambda _item: self._edit_custom_phrase())
        custom_layout.addWidget(self.custom_phrases_table)
        custom_buttons = QHBoxLayout()
        add_phrase = ghost_button("Добавить", "plus")
        add_phrase.clicked.connect(self._add_custom_phrase)
        edit_phrase = ghost_button("Изменить", "edit")
        edit_phrase.clicked.connect(self._edit_custom_phrase)
        remove_phrase = ghost_button("Удалить", "trash")
        remove_phrase.clicked.connect(self._remove_custom_phrase)
        play_phrase = ghost_button("Прослушать", "play")
        play_phrase.clicked.connect(self._play_custom_phrase)
        custom_buttons.addWidget(add_phrase)
        custom_buttons.addWidget(edit_phrase)
        custom_buttons.addWidget(remove_phrase)
        custom_buttons.addStretch(1)
        custom_buttons.addWidget(play_phrase)
        custom_layout.addLayout(custom_buttons)
        layout.addWidget(custom_group)
        layout.addStretch(1)
        self._add_page("Голос", _scrollable(page))

    def _set_custom_phrases(self, mapping: dict[str, str]) -> None:
        self.custom_phrases_table.setRowCount(0)
        for phrase, path in mapping.items():
            self._upsert_custom_row(str(phrase), str(path))

    def _upsert_custom_row(self, phrase: str, path: str) -> None:
        for row in range(self.custom_phrases_table.rowCount()):
            item = self.custom_phrases_table.item(row, 0)
            if item is not None and item.text().casefold() == phrase.casefold():
                self.custom_phrases_table.item(row, 1).setText(path)
                self.custom_phrases_table.item(row, 1).setToolTip(path)
                return
        row = self.custom_phrases_table.rowCount()
        self.custom_phrases_table.insertRow(row)
        phrase_item = QTableWidgetItem(phrase)
        path_item = QTableWidgetItem(path)
        path_item.setToolTip(path)
        self.custom_phrases_table.setItem(row, 0, phrase_item)
        self.custom_phrases_table.setItem(row, 1, path_item)

    def _add_custom_phrase(self) -> None:
        phrase, ok = QInputDialog.getText(self, "Новая фраза", "Фраза, которую произносит пользователь:")
        if not ok or not phrase.strip():
            return
        path, _ = QFileDialog.getOpenFileName(self, "WAV-файл", "", "Звук (*.wav)")
        if not path:
            return
        if not Path(path).is_file():
            QMessageBox.warning(self, "Фраза", "WAV-файл не найден.")
            return
        self._upsert_custom_row(phrase.strip(), str(Path(path)))
        self.status_label.setText("Фраза добавлена. Не забудьте сохранить настройки.")

    def _edit_custom_phrase(self) -> None:
        row = self.custom_phrases_table.currentRow()
        if row < 0:
            return
        phrase_item = self.custom_phrases_table.item(row, 0)
        path_item = self.custom_phrases_table.item(row, 1)
        if phrase_item is None or path_item is None:
            return
        phrase, ok = QInputDialog.getText(
            self, "Изменить фразу", "Фраза:", text=phrase_item.text()
        )
        if not ok or not phrase.strip():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "WAV-файл", path_item.text(), "Звук (*.wav)"
        )
        if not path:
            return
        phrase_item.setText(phrase.strip())
        path_item.setText(str(Path(path)))
        path_item.setToolTip(str(Path(path)))

    def _remove_custom_phrase(self) -> None:
        row = self.custom_phrases_table.currentRow()
        if row >= 0:
            self.custom_phrases_table.removeRow(row)

    def _play_custom_phrase(self) -> None:
        row = self.custom_phrases_table.currentRow()
        if row < 0:
            return
        item = self.custom_phrases_table.item(row, 1)
        if item is None:
            return
        path = Path(item.text())
        if not path.is_file():
            QMessageBox.warning(self, "Фраза", "WAV-файл не найден.")
            return
        try:
            import winsound

            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception as exc:
            QMessageBox.warning(self, "Фраза", f"Не удалось проиграть WAV: {exc}")

    def _custom_phrases(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for row in range(self.custom_phrases_table.rowCount()):
            phrase_item = self.custom_phrases_table.item(row, 0)
            path_item = self.custom_phrases_table.item(row, 1)
            if phrase_item is None or path_item is None:
                continue
            phrase = phrase_item.text().strip()
            path = path_item.text().strip()
            if phrase and path:
                result[phrase] = path
        return result

    def _browse_stt_model(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка модели Vosk")
        if not folder:
            return
        if not Path(folder, "conf").is_dir():
            QMessageBox.warning(
                self,
                "Модель Vosk",
                "В выбранной папке нет каталога conf. Укажите корень распакованной модели.",
            )
            return
        self.stt_path_edit.setText(folder)
        self.model_status.setText(f"Выбрана модель: {folder}. Перезапустите микрофон после сохранения.")

    def _browse_piper_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите piper.exe", "", "Программа Piper (piper.exe);;Все файлы (*)"
        )
        if path:
            self.piper_exe.setText(path)

    def _browse_piper_model(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите голос Piper", "", "Голос Piper (*.onnx);;Все файлы (*)"
        )
        if path:
            self.piper_model.setText(path)
            self._refresh_voices()

    def _test_microphone(self) -> None:
        if self.runtime is None:
            self.mic_test_status.setText("Фоновый runtime недоступен.")
            return
        self.mic_test_button.setEnabled(False)
        self.mic_test_status.setText("Говорите 3–5 секунд…")
        future = self.runtime.submit(
            self.stt.listen_once_async(max_seconds=6.0, silence_seconds=0.7)
        )

        def done(fut) -> None:
            try:
                text = fut.result()
                message = f"Услышано: {text}" if text else "Речь не распознана. Проверьте микрофон и чувствительность."
            except Exception as exc:
                message = f"Ошибка микрофона: {exc}"
            self.mic_test_finished.emit(message)

        future.add_done_callback(done)

    def _on_mic_test_finished(self, message: str) -> None:
        self.mic_test_button.setEnabled(True)
        self.mic_test_status.setText(message)

    def _calibrate_microphone(self) -> None:
        if self.runtime is None:
            self.mic_test_status.setText("Фоновый runtime недоступен.")
            return
        self.calibrate_button.setEnabled(False)
        self.mic_test_status.setText("Измеряю шум… не говорите 1–2 секунды.")
        future = self.runtime.submit(asyncio.to_thread(self.stt.measure_noise, 1.5))

        def done(fut) -> None:
            try:
                noise = float(fut.result())
                target = max(0.008, min(0.02, noise * 2.5))
                sensitivity = int(round((1.0 - (target - 0.002) / 0.018) * 100))
                sensitivity = max(20, min(95, sensitivity))
                self.mic_calibrated.emit(
                    sensitivity,
                    f"Шум {noise:.3f}. Чувствительность: {sensitivity}%.",
                )
            except Exception as exc:
                self.mic_calibrated.emit(-1, f"Ошибка калибровки: {exc}")

        future.add_done_callback(done)

    def _on_mic_calibrated(self, sensitivity: int, message: str) -> None:
        self.calibrate_button.setEnabled(True)
        if sensitivity >= 0:
            self.sensitivity.setValue(sensitivity)
        self.mic_test_status.setText(message)

    def _refresh_devices(self) -> None:
        current = self.device_combo.currentData() if self.device_combo.count() else ""
        self.device_combo.clear()
        self.device_combo.addItem("Системный микрофон по умолчанию", "")
        try:
            for device in self.stt.input_devices():
                self.device_combo.addItem(device["name"], device["name"])
        except Exception as exc:
            log.debug("Device refresh failed: %s", exc)
        index = self.device_combo.findData(current)
        if index >= 0:
            self.device_combo.setCurrentIndex(index)
        status = self.stt.status()
        self.model_status.setText(status.message)
        self.model_status.setStyleSheet("color: #42f5a7;" if status.available else "color: #ffbf5a;")

    def _refresh_voices(self) -> None:
        current = self.tts_voice.currentText()
        engine = self.tts_engine.currentData()
        self.tts_voice.clear()
        try:
            voices = self.tts.voices(engine)
        except Exception:
            voices = []
        self.tts_voice.addItems(voices)
        if current:
            index = self.tts_voice.findText(current)
            if index >= 0:
                self.tts_voice.setCurrentIndex(index)
            elif engine in {"sapi5", "silero"} and voices:
                # These engines only understand their own voice list.  Do not
                # leave an Edge voice name in the box: SAPI would silently
                # speak with its first/base system voice instead.
                self.tts_voice.setCurrentIndex(0)
            else:
                self.tts_voice.setCurrentText(current)

    def _apply_gender_voice(self) -> None:
        engine = self.tts_engine.currentData()
        gender = self.tts_gender.currentData()
        if gender == "auto":
            return
        try:
            voices = self.tts.voices(engine)
        except Exception:
            voices = []
        if not voices:
            return
        preferred = ""
        if engine == "edge":
            preferred = "ru-RU-DmitryNeural" if gender == "male" else "ru-RU-SvetlanaNeural"
        elif engine == "silero":
            preferred = "aidar" if gender == "male" else "baya"
        elif engine == "piper":
            preferred = voices[0] if voices else ""
        elif engine == "sapi5":
            markers = ("pavel", "dmitry", "yuri", "male", "муж") if gender == "male" else (
                "irina", "svetlana", "female", "жен"
            )
            for candidate in voices:
                if any(marker in candidate.casefold() for marker in markers):
                    preferred = candidate
                    break
        if preferred and preferred in voices:
            self.tts_voice.setCurrentText(preferred)
        elif engine == "sapi5" and gender == "male":
            if voices:
                self.tts_voice.setCurrentText(voices[0])
            self.status_label.setText(
                "Мужской системный голос SAPI5 не найден. Доступен только: "
                + (voices[0] if voices else "системный голос")
                + ". Установите мужской голос Windows или используйте Edge-TTS / Silero."
            )

    def _test_voice(self) -> None:
        try:
            engine = self.tts_engine.currentData()
            voice = self.tts_voice.currentText().strip() or None
            self.status_label.setText(
                f"Проверка: {engine} · {voice or 'голос по умолчанию'}…"
            )
            # force=True bypasses the 5-minute Edge fallback cooldown: an
            # explicit test must use the engine/voice currently selected in
            # the dialog, even if a previous online attempt failed.
            self.tts.speak(
                "Проверка голоса Dekstor. Система готова.",
                voice,
                engine=engine,
                force=True,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Озвучка", str(exc))

    def _on_tts_engine_used(self, engine: str, voice: str) -> None:
        if engine == "edge":
            self.status_label.setText(f"Озвучка: Edge-TTS · {voice}")
        elif engine == "silero":
            self.status_label.setText(f"Озвучка: Silero · {voice}")
        elif engine == "piper":
            self.status_label.setText(f"Озвучка: Piper · {voice} (локально)")
        elif voice == "системный fallback":
            error = str(getattr(self.tts, "last_error", "") or "")[:180]
            self.status_label.setText(
                "Озвучка: системный SAPI5 — Edge/Silero недоступны. " + error
            )
        else:
            self.status_label.setText(f"Озвучка: системный SAPI5 · {voice}")

    # ------------------------------------------------------------------
    # AI
    # ------------------------------------------------------------------
    def _build_ai(self) -> None:
        page, layout = _section("ИИ", "Облако DeepSeek или полностью локальная модель Ollama. Ключ DeepSeek хранится в Windows Credential Manager, не в config.json.")
        form = QFormLayout()
        form.setSpacing(9)
        self.ai_provider = QComboBox()
        self.ai_provider.addItem("DeepSeek — облако", "deepseek")
        self.ai_provider.addItem("Ollama — локально, без интернета", "ollama")
        self.ai_provider.currentIndexChanged.connect(self._ai_provider_changed)
        form.addRow("Провайдер ИИ", self.ai_provider)
        key_row = QHBoxLayout()
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("sk-…")
        key_row.addWidget(self.api_key, 1)
        self.show_key = QCheckBox("Показать")
        self.show_key.toggled.connect(
            lambda checked: self.api_key.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        key_row.addWidget(self.show_key)
        form.addRow("API-ключ", key_row)
        self.ai_model = QComboBox()
        self.ai_model.addItem("deepseek-chat — быстрый", "deepseek-chat")
        self.ai_model.addItem("deepseek-reasoner — рассуждения", "deepseek-reasoner")
        self.ai_model.addItem("deepseek-flash — фото и документы", "deepseek-flash")
        form.addRow("Модель", self.ai_model)
        self.system_prompt = QPlainTextEdit()
        self.system_prompt.setFixedHeight(100)
        form.addRow("Системный промпт", self.system_prompt)
        self.context_messages = QSpinBox()
        self.context_messages.setRange(2, 100)
        form.addRow("Глубина контекста", self.context_messages)
        temp_row = QHBoxLayout()
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0.0, 2.0)
        self.temperature.setSingleStep(0.1)
        self.temperature.setDecimals(1)
        temp_row.addWidget(self.temperature)
        temp_row.addWidget(QLabel("0 — строго, 2 — креативно"))
        temp_row.addStretch(1)
        form.addRow("Температура", temp_row)
        self.ai_timeout = QDoubleSpinBox()
        self.ai_timeout.setRange(5.0, 120.0)
        self.ai_timeout.setSuffix(" сек")
        form.addRow("Таймаут", self.ai_timeout)
        self.api_base = QLineEdit()
        self.api_base.setPlaceholderText("https://api.deepseek.com")
        form.addRow("API Base URL", self.api_base)
        self.stream_check = QCheckBox("Потоковый ответ (streaming)")
        self.tools_check = QCheckBox("Разрешить ИИ вызывать сценарии (function calling, экспериментально)")
        form.addRow("", self.stream_check)
        form.addRow("", self.tools_check)
        layout.addLayout(form)

        ollama_group = QGroupBox("Ollama — локальный ИИ")
        ollama_form = QFormLayout()
        ollama_form.setSpacing(9)
        self.ollama_url = QLineEdit()
        self.ollama_url.setPlaceholderText("http://127.0.0.1:11434")
        ollama_form.addRow("Адрес Ollama", self.ollama_url)
        model_row = QHBoxLayout()
        self.ollama_model = QComboBox()
        self.ollama_model.setEditable(True)
        self.ollama_model.setMinimumWidth(220)
        self.ollama_model.setToolTip("Модель для обычного чата. Например: gemma4:e2b, ornith:9b.")
        model_row.addWidget(self.ollama_model, 1)
        self.ollama_refresh_button = ghost_button("Модели", "refresh")
        self.ollama_refresh_button.setToolTip("Получить список установленных моделей Ollama.")
        self.ollama_refresh_button.clicked.connect(self._refresh_ollama_models)
        model_row.addWidget(self.ollama_refresh_button)
        ollama_form.addRow("Текстовая модель", model_row)
        self.ollama_vision_model = QComboBox()
        self.ollama_vision_model.setEditable(True)
        self.ollama_vision_model.setMinimumWidth(220)
        self.ollama_vision_model.setToolTip("Модель со зрением для скриншотов. Например: gemma4:e2b, llava:7b.")
        ollama_form.addRow("Vision-модель", self.ollama_vision_model)
        self.fallback_check = QCheckBox("Если Ollama недоступна — ответить через DeepSeek")
        self.fallback_check.setToolTip("Для скриншотов облачный fallback разрешён только при включённом облачном зрении.")
        ollama_form.addRow("", self.fallback_check)
        ollama_group.setLayout(ollama_form)
        layout.addWidget(ollama_group)

        safe_group = QGroupBox("Безопасность и зрение")
        safe_layout = QVBoxLayout(safe_group)
        self.cloud_vision_check = QCheckBox("Разрешить отправлять скриншоты в облачный DeepSeek без отдельного вопроса")
        self.cloud_vision_check.setToolTip(
            "Выключено по умолчанию: перед каждым облачным скриншотом приложение спрашивает подтверждение."
        )
        self.control_check = QCheckBox("Разрешить ИИ управлять компьютером (UI Automation и Vision)")
        self.control_check.setToolTip(
            "ИИ сможет нажимать кнопки, вводить текст и открывать приложения. Обычные действия выполняются сразу, "
            "опасные (закрыть/удалить/установить/оплатить/системные) требуют подтверждения. "
            "Shell, пароли, банки и удаление файлов запрещены. По умолчанию выключено. "
            "При провайдере DeepSeek названия окон и прочитанный текст уходят в облако; "
            "для приватности выберите Ollama."
        )
        safe_layout.addWidget(self.cloud_vision_check)
        safe_layout.addWidget(self.control_check)
        safe_note = QLabel(
            "Зрение только читает экран. Управление — отдельный режим: ИИ предлагает действие, "
            "вы подтверждаете, приложение выполняет через UI Automation и пишет результат в ленту."
        )
        safe_note.setObjectName("Small")
        safe_note.setWordWrap(True)
        safe_layout.addWidget(safe_note)
        layout.addWidget(safe_group)

        test_row = QHBoxLayout()
        self.ai_test_button = primary_button("Проверить подключение", "spark")
        self.ai_test_button.clicked.connect(self._test_ai)
        test_row.addWidget(self.ai_test_button)
        self.ai_status = QLabel("")
        self.ai_status.setObjectName("Small")
        test_row.addWidget(self.ai_status, 1)
        layout.addLayout(test_row)
        layout.addStretch(1)
        self._ai_provider_changed()
        self._add_page("ИИ", _scrollable(page))

    def _ai_provider_changed(self) -> None:
        local = self.ai_provider.currentData() == "ollama"
        for widget in (
            self.api_key, self.show_key, self.ai_model, self.api_base,
        ):
            widget.setEnabled(not local)
        for widget in (
            self.ollama_url, self.ollama_model, self.ollama_vision_model,
            self.ollama_refresh_button, self.fallback_check,
        ):
            widget.setEnabled(local)
        if hasattr(self, "ai_test_button"):
            self.ai_test_button.setText("Проверить Ollama" if local else "Проверить DeepSeek")
        if local:
            self.ai_status.setText("Ollama работает локально: тексты и скриншоты не уходят в облако.")

    def _ollama_temp_config(self, include_model: str = ""):
        values = {
            "ollama_url": self.ollama_url.text().strip() or "http://127.0.0.1:11434",
            "ollama_model": include_model or self.ollama_model.currentText().strip(),
            "ollama_vision_model": self.ollama_vision_model.currentText().strip(),
        }
        return self.config.merged_with({"ai": values})

    def _refresh_ollama_models(self) -> None:
        if self.runtime is None:
            self.ai_status.setText("Фоновый runtime недоступен.")
            return
        self.ollama_refresh_button.setEnabled(False)
        self.ai_status.setText("Получаю список моделей Ollama…")
        try:
            temp = self._ollama_temp_config()
        except Exception as exc:
            self.ai_status.setText(str(exc))
            self.ollama_refresh_button.setEnabled(True)
            return
        client = OllamaClient(lambda: temp)
        future = self.runtime.submit(self._fetch_ollama_models(client))

        def done(fut) -> None:
            try:
                models = fut.result()
                self.ollama_models_ready.emit(True, models, f"Найдено моделей: {len(models)}")
            except Exception as exc:
                self.ollama_models_ready.emit(False, [], str(exc))

        future.add_done_callback(done)

    @staticmethod
    async def _fetch_ollama_models(client: OllamaClient) -> list[str]:
        return await client.list_models()

    def _on_ollama_models_ready(self, success: bool, models: list[str], message: str) -> None:
        self.ollama_refresh_button.setEnabled(True)
        self.ai_status.setText(message[:220])
        self.ai_status.setStyleSheet("color: #42f5a7;" if success else "color: #ff6b7a;")
        if not success:
            return
        for combo in (self.ollama_model, self.ollama_vision_model):
            current = combo.currentText().strip()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(models)
            if current:
                index = combo.findText(current)
                if index >= 0:
                    combo.setCurrentIndex(index)
                else:
                    combo.setCurrentText(current)
            combo.blockSignals(False)

    def _test_ollama(self) -> None:
        if self.runtime is None:
            self.ai_status.setText("Фоновый runtime недоступен.")
            return
        model = self.ollama_model.currentText().strip()
        if not model:
            self.ai_status.setText("Укажите текстовую модель Ollama.")
            return
        try:
            temp = self._ollama_temp_config(model)
        except Exception as exc:
            self.ai_status.setText(str(exc))
            return
        client = OllamaClient(lambda: temp)
        self.ai_test_button.setEnabled(False)
        self.ai_status.setText("Проверяю Ollama и модель…")
        future = self.runtime.submit(client.test_connection(model))

        def done(fut) -> None:
            try:
                text = fut.result()
                self.ai_test_finished.emit(True, f"Ollama: {text or 'ответ получен'}")
            except Exception as exc:
                self.ai_test_finished.emit(False, str(exc))

        future.add_done_callback(done)

    def _test_ai(self) -> None:
        if self.ai_provider.currentData() == "ollama":
            self._test_ollama()
            return
        key = self.api_key.text().strip()
        if not key:
            QMessageBox.information(self, "DeepSeek", "Сначала введите API-ключ.")
            return
        if self.runtime is None:
            self.ai_status.setText("Фоновый runtime недоступен.")
            return
        try:
            temp = self.config.merged_with(
                {
                    "ai": {
                        "api_base": self.api_base.text().strip() or "https://api.deepseek.com",
                        "model": self.ai_model.currentData(),
                        "timeout_seconds": self.ai_timeout.value(),
                    }
                }
            )
        except Exception as exc:
            self.ai_status.setText(str(exc))
            return
        client = DeepSeekClient(MemorySecretStore(key), lambda: temp)
        self.ai_test_button.setEnabled(False)
        self.ai_status.setText("Проверяю…")
        future = self.runtime.submit(
            client.complete(
                [{"role": "user", "content": "Ответь одним словом: готов"}],
                model=self.ai_model.currentData(),
                max_tokens=8,
            )
        )

        def done(fut) -> None:
            try:
                text = fut.result()
                self.ai_test_finished.emit(True, text or "Ответ получен")
            except Exception as exc:
                self.ai_test_finished.emit(False, str(exc))

        future.add_done_callback(done)

    def _on_ai_test_finished(self, success: bool, message: str) -> None:
        self.ai_test_button.setEnabled(True)
        self.ai_status.setText(message[:180])
        self.ai_status.setStyleSheet("color: #42f5a7;" if success else "color: #ff6b7a;")

    # ------------------------------------------------------------------
    # Commands / scenarios shortcuts
    # ------------------------------------------------------------------
    def _build_operator(self) -> None:
        page, layout = _section(
            "Агент и управление компьютером",
            "Экспериментальный оператор: один выбранный провайдер ведёт задачу целиком. "
            "В чистых режимах второй ИИ не вызывается. Опасные и системные команды "
            "ИИ не выполняет — только предлагает; выключение/перезагрузка остаются "
            "отдельными системными командами с подтверждением.",
        )
        form = QFormLayout()
        form.setSpacing(10)
        self.operator_enabled_check = QCheckBox("Включить Агента и ИИ-оператора")
        form.addRow("", self.operator_enabled_check)
        self.operator_provider_combo = QComboBox()
        self.operator_provider_combo.addItem("DeepSeek — облако (максимум качества)", "deepseek")
        self.operator_provider_combo.addItem("Локальная модель — Ollama (приватность, офлайн)", "local")
        self.operator_provider_combo.addItem("Гибрид — DeepSeek-план + локальное зрение", "hybrid")
        form.addRow("Кто управляет:", self.operator_provider_combo)
        self.operator_mode_combo = QComboBox()
        self.operator_mode_combo.addItem("Умное управление (безопасные действия выполняются)", "manage")
        self.operator_mode_combo.addItem("Только рекомендации (ИИ ничего не нажимает)", "recommend")
        self.operator_mode_combo.addItem("Пробный запуск (dry-run) — показать, что сделал бы, ничего не нажимая", "dry_run")
        self.operator_mode_combo.addItem("Только показ (guide) — указывать элементы, не нажимая", "guide")
        form.addRow("Режим:", self.operator_mode_combo)
        self.operator_private_capture_check = QCheckBox(
            "Приватный захват: Агент видит только активное окно, а не весь экран"
        )
        self.operator_private_capture_check.setToolTip(
            "В скриншоты для ИИ попадает только выбранное окно; другие вкладки, чаты и файлы "
            "не отправляются. Задачи, где нужно видеть два окна сразу, в этом режиме недоступны."
        )
        form.addRow("", self.operator_private_capture_check)
        self.operator_engine_combo = QComboBox()
        self.operator_engine_combo.addItem("Google", "google")
        self.operator_engine_combo.addItem("Яндекс", "yandex")
        form.addRow("Поиск в управляемом браузере:", self.operator_engine_combo)
        self.agent_default_check = QCheckBox(
            "Режим «Агент» (Skydive) по умолчанию — для всех действий, без префикса"
        )
        self.agent_default_check.setToolTip(
            "Если включено, команды действий идут в постоянный цикл «Агент»: видит весь экран, "
            "сам кликает/печатает, показывает курсор и панель Пауза/Стоп. "
            "Снимите галочку, чтобы вернуть базовый режим быстрых навыков "
            "(одна команда → один навык). Префиксы «Агент:» и «Навыки:» работают всегда."
        )
        form.addRow("", self.agent_default_check)
        self.agent_speed_combo = QComboBox()
        self.agent_speed_combo.addItem("Вдумчиво — медленнее, паузы заметнее", "deliberate")
        self.agent_speed_combo.addItem("Сбалансированно", "balanced")
        self.agent_speed_combo.addItem("Быстро — минимальные паузы", "fast")
        form.addRow("Скорость действий Агента:", self.agent_speed_combo)
        self.agent_local_helper_check = QCheckBox(
            "Локальный помощник (Ollama): короткие текстовые подсказки Агенту"
        )
        self.agent_local_helper_check.setToolTip(
            "Дополнительно спрашивает локальную модель (без отправки скриншотов) о 1–2 подсказках "
            "к следующему шагу. При недоступности Ollama или таймауте подсказка игнорируется. "
            "Советы не выполняют действий и не отменяют политику."
        )
        form.addRow("", self.agent_local_helper_check)
        self.agent_instructions_edit = QPlainTextEdit()
        self.agent_instructions_edit.setMaximumHeight(90)
        self.agent_instructions_edit.setPlaceholderText(
            "Например: используй Блокнот вместо Word; не открывай лишние окна; отвечай по-русски."
        )
        form.addRow("Инструкции для Агента:", self.agent_instructions_edit)
        self.operator_browser_engine_hint = QLabel(
            "Веб-задачи идут в отдельном Chrome-профиле Dekstor (не в основном Chrome). "
            "Discord: микрофон/наушники — горячие клавиши профиля. «Танки»: ярлык → кнопка «Играть»."
        )
        self.operator_browser_engine_hint.setObjectName("Muted")
        self.operator_browser_engine_hint.setWordWrap(True)
        form.addRow("", self.operator_browser_engine_hint)
        layout.addLayout(form)
        self._add_page("Агент", _scrollable(page))

    def _build_remote(self) -> None:
        page, layout = _section(
            "Удалённое управление (VK)",
            "Управление этим ПК через VK-бота сообщества. Работает без VPN и без своего сервера: "
            "ПК сам подключается к VK по Long Poll, входящие порты не открываются.",
        )
        warn = QLabel(
            "⚠ Удалённое управление даёт доступ к вашему компьютеру. Включайте его только для своего аккаунта VK. "
            "Никому не передавайте токен бота и код привязки. Обычные действия выполняются сразу, "
            "опасные (закрыть/удалить/установить/оплатить/выключить) требуют подтверждения в VK-чате."
        )
        warn.setWordWrap(True)
        warn.setObjectName("Small")
        layout.addWidget(warn)

        guide = QLabel(
            "Как создать бота:\n"
            "1. Создайте сообщество VK (можно закрытое) — например, «Dekstor Remote».\n"
            "2. Управление → Дополнительно → Работа с API → Long Poll API: включить; "
            "в типах событий отметить message_new и message_event.\n"
            "3. В разделе «Сообщения» включить сообщения сообщества.\n"
            "4. Создайте ключ доступа (токен сообщества) с правами «Сообщения сообщества» "
            "(при необходимости — «Управление сообществом»).\n"
            "5. Скопируйте ID сообщества и токен сюда. Названия пунктов VK могут немного отличаться."
        )
        guide.setWordWrap(True)
        guide.setObjectName("Small")
        layout.addWidget(guide)

        group = QGroupBox("Подключение к VK")
        form = QFormLayout(group)
        form.setSpacing(10)
        self.remote_enabled_check = QCheckBox("Включить удалённое управление через VK")
        form.addRow("", self.remote_enabled_check)

        self.remote_vk_community_id = QLineEdit()
        self.remote_vk_community_id.setPlaceholderText("Числовой ID сообщества, например 123456789")
        form.addRow("ID сообщества", self.remote_vk_community_id)

        self.remote_vk_token = QLineEdit()
        self.remote_vk_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.remote_vk_token.setPlaceholderText("Токен сообщества (ключ доступа)")
        form.addRow("Токен бота", self.remote_vk_token)
        self.remote_token_clear_check = QCheckBox("Удалить сохранённый токен")
        self.remote_token_clear_check.setToolTip("При сохранении удалит токен из Windows Credential Manager.")
        form.addRow("", self.remote_token_clear_check)

        self.remote_vk_allowed_user_id = QLineEdit()
        self.remote_vk_allowed_user_id.setPlaceholderText("0 — привязать по коду; или ваш числовой VK ID")
        self.remote_vk_allowed_user_id.textChanged.connect(self._refresh_remote_labels)
        form.addRow("Разрешённый VK ID", self.remote_vk_allowed_user_id)
        note = QLabel(
            "Если оставить 0, после запуска Dekstor покажет одноразовый код: отправьте боту /start КОД "
            "со своего аккаунта. Другой аккаунт не сможет управлять ПК. Токен хранится в Windows Credential Manager."
        )
        note.setWordWrap(True)
        note.setObjectName("Small")
        form.addRow("", note)
        layout.addWidget(group)

        pairing_group = QGroupBox("Привязка и состояние")
        pairing_layout = QVBoxLayout(pairing_group)
        self.remote_pairing_label = QLabel("")
        self.remote_pairing_label.setWordWrap(True)
        self.remote_pairing_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pairing_layout.addWidget(self.remote_pairing_label)
        self.remote_status_label = QLabel("")
        self.remote_status_label.setWordWrap(True)
        self.remote_status_label.setObjectName("Small")
        pairing_layout.addWidget(self.remote_status_label)
        layout.addWidget(pairing_group)

        layout.addStretch(1)
        self._add_page("Удалённое управление (VK)", _scrollable(page))

    def _refresh_remote_labels(self) -> None:
        allowed = 0
        try:
            allowed = int(self.remote_vk_allowed_user_id.text().strip() or 0)
        except ValueError:
            pass
        code = ""
        if self._remote_pairing_code is not None:
            try:
                code = self._remote_pairing_code() or ""
            except Exception:
                code = ""
        if allowed:
            pairing = f"Привязанный аккаунт: VK ID {allowed}. Другие аккаунты игнорируются."
        elif code:
            pairing = (
                f"Код привязки: {code}\n"
                f"Отправьте боту в VK: /start {code}\n"
                "Код действует 30 минут и используется один раз."
            )
        else:
            pairing = (
                "Код привязки появится здесь и в чате Dekstor после сохранения настроек и запуска службы. "
                "Также можно ввести свой VK ID в поле выше."
            )
        self.remote_pairing_label.setText(pairing)
        status = ""
        if self._remote_status is not None:
            try:
                status = self._remote_status() or ""
            except Exception:
                status = ""
        self.remote_status_label.setText(f"Состояние: {status}" if status else "")

    def _build_connections(self) -> None:
        page, layout = _section(
            "Подключения",
            "Локальные источники для сводки дня. Ключи и пароли хранятся только в Windows Credential Manager; в config.json их нет.",
        )
        self.connections_status = QLabel("")
        self.connections_status.setObjectName("Small")
        self.connections_status.setWordWrap(True)

        news_group = QGroupBox("Новости — RSS, без аккаунта")
        news_layout = QVBoxLayout(news_group)
        self.connectors_news_check = QCheckBox("Включать новости в сводку")
        news_layout.addWidget(self.connectors_news_check)
        self.news_feeds = QPlainTextEdit()
        self.news_feeds.setFixedHeight(105)
        self.news_feeds.setPlaceholderText(
            "Одна RSS-ссылка на строку. Например:\n"
            "https://ria.ru/export/rss2/archive/index.xml\n"
            "https://habr.com/ru/rss/news/?fl=ru"
        )
        news_layout.addWidget(self.news_feeds)
        news_form = QFormLayout()
        self.news_limit = QSpinBox()
        self.news_limit.setRange(1, 20)
        self.news_limit.setSuffix(" заголовков")
        news_form.addRow("Сколько показать", self.news_limit)
        news_layout.addLayout(news_form)
        news_help = QLabel(
            "RSS не требует ключа и входа. Можно оставить стандартные источники "
            "или вставить свои RSS-ссылки. Заголовки и ссылки никуда не отправляются."
        )
        news_help.setObjectName("Small")
        news_help.setWordWrap(True)
        news_layout.addWidget(news_help)
        layout.addWidget(news_group)

        weather_group = QGroupBox("Погода — Open-Meteo, без ключа")
        weather_layout = QVBoxLayout(weather_group)
        self.weather_check = QCheckBox("Включать погоду в сводку")
        weather_layout.addWidget(self.weather_check)
        weather_row = QHBoxLayout()
        self.weather_city = QLineEdit()
        self.weather_city.setPlaceholderText("Например: Москва, Санкт-Петербург, Казань")
        weather_row.addWidget(self.weather_city, 1)
        self.weather_geocode_button = ghost_button("Проверить город", "search")
        self.weather_geocode_button.clicked.connect(self._geocode_weather)
        weather_row.addWidget(self.weather_geocode_button)
        weather_layout.addLayout(weather_row)
        weather_help = QLabel(
            "Город ищется через бесплатный Open-Meteo Geocoding. Ключ и регистрация не нужны."
        )
        weather_help.setObjectName("Small")
        weather_help.setWordWrap(True)
        weather_layout.addWidget(weather_help)
        layout.addWidget(weather_group)

        email_group = QGroupBox("Почта — IMAP, только чтение")
        email_layout = QVBoxLayout(email_group)
        self.connectors_email_check = QCheckBox("Включать почту в сводку")
        email_layout.addWidget(self.connectors_email_check)
        self.email_accounts_table = QTableWidget(0, 3)
        self.email_accounts_table.setHorizontalHeaderLabels(["Название", "Email", "IMAP"])
        self.email_accounts_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.email_accounts_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.email_accounts_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.email_accounts_table.verticalHeader().setVisible(False)
        self.email_accounts_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.email_accounts_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.email_accounts_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.email_accounts_table.setMaximumHeight(130)
        email_layout.addWidget(self.email_accounts_table)
        email_buttons = QHBoxLayout()
        for text, slot in (
            ("Добавить ящик", self._add_email_account),
            ("Изменить", self._edit_email_account),
            ("Удалить", self._remove_email_account),
            ("Проверить", self._test_email_account),
        ):
            button = ghost_button(text, "plus" if text.startswith("Добавить") else "search")
            button.clicked.connect(slot)
            email_buttons.addWidget(button)
        email_buttons.addStretch(1)
        email_layout.addLayout(email_buttons)
        email_form = QFormLayout()
        self.email_limit = QSpinBox()
        self.email_limit.setRange(1, 20)
        self.email_limit.setSuffix(" писем с ящика")
        email_form.addRow("Сколько показать", self.email_limit)
        self.email_days = QSpinBox()
        self.email_days.setRange(1, 14)
        self.email_days.setSuffix(" дней")
        email_form.addRow("Период", self.email_days)
        self.email_unread_check = QCheckBox("Только непрочитанные")
        email_form.addRow("", self.email_unread_check)
        email_layout.addLayout(email_form)
        email_help = QLabel(
            "Почта читается только через IMAP: отправитель, тема и дата. Письма не "
            "отмечаются прочитанными, тела и вложения не сохраняются. Нужен <b>пароль "
            "приложения</b>, а не основной пароль:<br>"
            "• Яндекс: сначала в Почте откройте Настройки → Почтовые программы → "
            "разрешите доступ почтовым клиентам (IMAP) и сохраните. Затем "
            "<a href='https://id.yandex.ru/security/app-passwords'>id.yandex.ru → Пароли приложений</a> → "
            "создайте пароль именно для «Почты». Сервер <code>imap.yandex.ru</code>, порт 993.<br>"
            "• Mail.ru: <a href='https://account.mail.ru/settings/applications'>account.mail.ru → Пароли для внешних приложений</a>, "
            "сервер <code>imap.mail.ru</code>, порт 993.<br>"
            "Gmail/Outlook требуют OAuth или пароль приложения; OAuth появится позже. "
            "Обычный пароль от почты вводить не нужно."
        )
        email_help.setOpenExternalLinks(True)
        email_help.setWordWrap(True)
        email_help.setObjectName("Small")
        email_layout.addWidget(email_help)
        layout.addWidget(email_group)

        steam_group = QGroupBox("Steam — Steam Web API, без пароля Steam")
        steam_layout = QVBoxLayout(steam_group)
        self.connectors_steam_check = QCheckBox("Включать мои игры Steam в сводку")
        steam_layout.addWidget(self.connectors_steam_check)
        self.steam_deals_check = QCheckBox(
            "Показывать скидки Steam (без ключа и без аккаунта)"
        )
        self.steam_deals_check.setToolTip(
            "Публичные актуальные скидки Steam Store для региона Россия, в рублях."
        )
        steam_layout.addWidget(self.steam_deals_check)
        deals_form = QFormLayout()
        self.steam_deals_limit = QSpinBox()
        self.steam_deals_limit.setRange(1, 50)
        self.steam_deals_limit.setSuffix(" скидок")
        self.steam_deals_limit.setToolTip("До 50 скидок: Steam отдаёт до 100 позиций, приложение сортирует по проценту.")
        deals_form.addRow("Сколько скидок", self.steam_deals_limit)
        steam_layout.addLayout(deals_form)
        steam_form = QFormLayout()
        steam_key_row = QHBoxLayout()
        self.steam_key = QLineEdit()
        self.steam_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.steam_key.setPlaceholderText("Вставьте Steam Web API key")
        steam_key_row.addWidget(self.steam_key, 1)
        self.steam_show_key = QCheckBox("Показать")
        self.steam_show_key.toggled.connect(
            lambda checked: self.steam_key.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        steam_key_row.addWidget(self.steam_show_key)
        steam_form.addRow("API key", steam_key_row)
        self.steam_id = QLineEdit()
        self.steam_id.setPlaceholderText("SteamID64 или ссылка на профиль Steam")
        steam_form.addRow("SteamID", self.steam_id)
        self.steam_limit = QSpinBox()
        self.steam_limit.setRange(1, 10)
        self.steam_limit.setSuffix(" игр")
        steam_form.addRow("Сколько показать", self.steam_limit)
        steam_layout.addLayout(steam_form)
        steam_row = QHBoxLayout()
        self.steam_test_button = ghost_button("Проверить Steam", "check")
        self.steam_test_button.clicked.connect(self._test_steam)
        steam_row.addWidget(self.steam_test_button)
        steam_row.addStretch(1)
        steam_layout.addLayout(steam_row)
        steam_help = QLabel(
            "Ключ: <a href='https://steamcommunity.com/dev/apikey'>steamcommunity.com/dev/apikey</a>. "
            "Это отдельный Web API key, не пароль Steam. Dekstor читает только публичные "
            "игры и новости; если профиль закрыт, часть данных будет недоступна. "
            "Пароль Steam не нужен. Скидки Steam — публичные, для них не нужны ни ключ, "
            "ни аккаунт; регион цен — Россия, рубли."
        )
        steam_help.setOpenExternalLinks(True)
        steam_help.setWordWrap(True)
        steam_help.setObjectName("Small")
        steam_layout.addWidget(steam_help)
        layout.addWidget(steam_group)

        digest_group = QGroupBox("Сводка дня")
        digest_layout = QVBoxLayout(digest_group)
        self.digest_on_start_check = QCheckBox(
            "Собирать сводку один раз в день при запуске приложения"
        )
        digest_layout.addWidget(self.digest_on_start_check)
        digest_note = QLabel(
            "Сводка собирается локально из выбранных источников и показывается в чате. "
            "Она не отправляется в DeepSeek. Кнопка «Сводка дня» находится в быстрых действиях справа; "
            "также работает команда «сводка дня»."
        )
        digest_note.setWordWrap(True)
        digest_note.setObjectName("Small")
        digest_layout.addWidget(digest_note)
        self.digest_last_label = QLabel("")
        self.digest_last_label.setObjectName("Small")
        digest_layout.addWidget(self.digest_last_label)
        layout.addWidget(digest_group)

        layout.addWidget(self.connections_status)
        layout.addStretch(1)
        self._add_page("Подключения", _scrollable(page))

    # ------------------------------------------------------------------
    # Connections helpers
    # ------------------------------------------------------------------
    def _refresh_email_table(self) -> None:
        self.email_accounts_table.setRowCount(len(self._email_accounts))
        for row, account in enumerate(self._email_accounts):
            name = QTableWidgetItem(str(account.get("label") or account.get("email") or "Почта"))
            name.setData(Qt.ItemDataRole.UserRole, account.get("id"))
            self.email_accounts_table.setItem(row, 0, name)
            self.email_accounts_table.setItem(row, 1, QTableWidgetItem(str(account.get("email", ""))))
            self.email_accounts_table.setItem(
                row, 2, QTableWidgetItem(f"{account.get('imap_host', '')}:{account.get('imap_port', 993)}")
            )

    def _selected_email_account(self) -> dict[str, Any] | None:
        row = self.email_accounts_table.currentRow()
        if row < 0:
            return None
        item = self.email_accounts_table.item(row, 0)
        account_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        for account in self._email_accounts:
            if account.get("id") == account_id:
                return account
        return None

    def _store_email_password(self, account_id: str, password: str) -> None:
        if self.secret_store is None:
            return
        try:
            self.connectors.set_email_password(account_id, password)
        except Exception as exc:
            QMessageBox.warning(self, "Почта", f"Не удалось сохранить пароль: {exc}")

    def _add_email_account(self) -> None:
        dialog = EmailAccountDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_account:
            return
        account = dialog.result_account
        self._store_email_password(str(account["id"]), str(account.get("password", "")))
        account.pop("password", None)
        self._email_accounts.append(account)
        self._refresh_email_table()

    def _edit_email_account(self) -> None:
        current = self._selected_email_account()
        if current is None:
            self.connections_status.setText("Выберите ящик в таблице.")
            return
        dialog = EmailAccountDialog(self, current)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_account:
            return
        account = dialog.result_account
        password = str(account.pop("password", ""))
        if password:
            self._store_email_password(str(account["id"]), password)
        for index, item in enumerate(self._email_accounts):
            if item.get("id") == account.get("id"):
                self._email_accounts[index] = account
                break
        self._refresh_email_table()

    def _remove_email_account(self) -> None:
        current = self._selected_email_account()
        if current is None:
            self.connections_status.setText("Выберите ящик в таблице.")
            return
        answer = QMessageBox.question(
            self, "Почта", f"Удалить подключение «{current.get('email', '')}» и его пароль?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.secret_store is not None:
            self.connectors.delete_email_password(str(current.get("id", "")))
        self._email_accounts = [
            item for item in self._email_accounts if item.get("id") != current.get("id")
        ]
        self._refresh_email_table()

    def _run_connector_task(self, message: str, coroutine) -> None:
        if self.runtime is None:
            self.connections_status.setText("Фоновый runtime недоступен.")
            return
        self.connections_status.setText(message)
        self.connections_status.setStyleSheet("color: #8194ad;")
        future = self.runtime.submit(coroutine)

        def done(fut) -> None:
            try:
                self.connection_test_finished.emit(True, str(fut.result()))
            except Exception as exc:
                self.connection_test_finished.emit(False, str(exc))

        future.add_done_callback(done)

    def _on_connection_test_finished(self, success: bool, message: str) -> None:
        self.connections_status.setText(message[:300])
        self.connections_status.setStyleSheet("color: #42f5a7;" if success else "color: #ff6b7a;")

    def _test_email_account(self) -> None:
        current = self._selected_email_account()
        if current is None:
            self.connections_status.setText("Выберите ящик в таблице.")
            return
        password = self.connectors.email_password(str(current.get("id", ""))) or ""
        if not password:
            self.connections_status.setText(
                "Пароль приложения не сохранён. Откройте «Изменить» и введите его."
            )
            return
        self._run_connector_task(
            f"Проверяю почту {current.get('email', '')}…",
            asyncio.to_thread(
                self.connectors.test_email,
                str(current.get("imap_host", "")),
                int(current.get("imap_port", 993)),
                str(current.get("username") or current.get("email", "")),
                password,
            ),
        )

    def _test_steam(self) -> None:
        key = self.steam_key.text().strip() or self.connectors.steam_key()
        if not key:
            self.connections_status.setText("Сначала вставьте Steam Web API key.")
            return
        self._run_connector_task(
            "Проверяю Steam…",
            asyncio.to_thread(self.connectors.test_steam, key, self.steam_id.text().strip()),
        )

    def _geocode_weather(self) -> None:
        city = self.weather_city.text().strip()
        if not city:
            self.connections_status.setText("Введите город.")
            return

        async def resolve() -> str:
            data = await asyncio.to_thread(self.connectors.geocode_city, city)
            return f"Город найден: {data.get('name')} ({data.get('country', '')}). Координаты будут определены автоматически."

        self._run_connector_task(f"Ищу город {city}…", resolve())

    def _build_automation(self) -> None:
        """Commands + scenarios in one page (two old tabs were just buttons)."""
        page, layout = _section(
            "Автоматизация",
            "Свои команды и сценарии: фраза или событие → цепочка действий. "
            "Конструкторы открываются в главном окне; здесь — количество и быстрый переход.",
        )
        commands_title = QLabel("Команды")
        commands_title.setObjectName("Subtitle")
        layout.addWidget(commands_title)
        count = len(self.store.commands.list()) if self.store is not None else 0
        layout.addWidget(QLabel(f"Сохранено команд: {count}"))
        button = primary_button("Открыть конструктор команд", "bolt")
        button.clicked.connect(self.open_commands_requested.emit)
        layout.addWidget(button)
        note = QLabel(
            "Поддерживаются фразы, глобальные хоткеи, cron, запуск Dekstor и события. "
            "Опасные действия требуют подтверждения."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addSpacing(16)
        scenarios_title = QLabel("Сценарии")
        scenarios_title.setObjectName("Subtitle")
        layout.addWidget(scenarios_title)
        count = len(self.store.scenarios.list()) if self.store is not None else 0
        layout.addWidget(QLabel(f"Сохранено сценариев: {count}"))
        button = primary_button("Открыть конструктор сценариев", "scenario")
        button.clicked.connect(self.open_scenarios_requested.emit)
        layout.addWidget(button)
        note = QLabel(
            "Сценарии объединяют команды, условия, задержки и вложенные шаги. "
            "Шаблоны «Работа», «Утро», «Игры», «Ночь» ждут включения в разделе «Сценарии»; экспорт/импорт — JSON."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        self._add_page("Автоматизация", _scrollable(page))

    def _build_journal_privacy(self) -> None:
        """Command journal + privacy/storage controls in a single page."""
        page, layout = _section(
            "Журнал и приватность",
            "Последние команды и локальное хранение данных. Всё остаётся на этом компьютере; телеметрии нет.",
        )
        note = QLabel(
            "Журнал команд хранится в памяти текущего запуска. Полные технические записи — в лог-файле, "
            "а V3-журнал задач — в data\\journal\\*.jsonl."
        )
        note.setObjectName("Small")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.journal_text = QPlainTextEdit()
        self.journal_text.setReadOnly(True)
        self.journal_text.setPlaceholderText("Пока команд не было.")
        self.journal_text.setMinimumHeight(260)
        layout.addWidget(self.journal_text, 1)
        row = QHBoxLayout()
        refresh = ghost_button("Обновить", "refresh")
        refresh.clicked.connect(self._refresh_journal)
        row.addWidget(refresh)
        row.addStretch(1)
        layout.addLayout(row)
        self._refresh_journal()
        layout.addSpacing(14)
        data_title = QLabel("Хранение данных")
        data_title.setObjectName("Subtitle")
        layout.addWidget(data_title)
        self.history_check = QCheckBox("Хранить историю чата локально")
        self.logs_check = QCheckBox("Хранить журнал действий в SQLite")
        self.telemetry_label = QLabel("Телеметрия отключена и не отправляется.")
        self.telemetry_label.setObjectName("Small")
        layout.addWidget(self.history_check)
        layout.addWidget(self.logs_check)
        layout.addWidget(self.telemetry_label)
        actions = QHBoxLayout()
        for text, icon, slot in (
            ("Очистить историю чата", "trash", self._clear_chat),
            ("Очистить журнал", "trash", self._clear_logs),
            ("Сбросить настройки", "refresh", self._reset_settings),
        ):
            action = ghost_button(text, icon)
            action.clicked.connect(slot)
            actions.addWidget(action)
        actions.addStretch(1)
        layout.addLayout(actions)
        transfer = QHBoxLayout()
        for text, icon, slot in (
            ("Экспорт настроек", "download", self._export_settings),
            ("Импорт настроек", "upload", self._import_settings),
        ):
            action = ghost_button(text, icon)
            action.clicked.connect(slot)
            transfer.addWidget(action)
        transfer.addStretch(1)
        layout.addLayout(transfer)
        layout.addSpacing(10)
        danger = QGroupBox("Удаление данных")
        danger_layout = QVBoxLayout(danger)
        danger_note = QLabel(
            "Удаляет историю чата, журналы, пользовательские команды и сценарии, а также сохранённый API-ключ. "
            "Приложение будет закрыто."
        )
        danger_note.setObjectName("Muted")
        danger_note.setWordWrap(True)
        danger_layout.addWidget(danger_note)
        delete_all = QPushButton("Удалить все данные Dekstor")
        delete_all.setProperty("role", "danger")
        delete_all.clicked.connect(self._delete_all)
        danger_layout.addWidget(delete_all)
        layout.addWidget(danger)
        layout.addStretch(1)
        self._add_page("Журнал и приватность", _scrollable(page))

    def _build_commands_section(self) -> None:
        page, layout = _section(
            "Команды",
            "Автономные команды создаются в визуальном конструкторе основного окна: фраза → цепочка действий.",
        )
        count = len(self.store.commands.list()) if self.store is not None else 0
        layout.addWidget(QLabel(f"Сохранено команд: {count}"))
        button = primary_button("Открыть конструктор команд", "bolt")
        button.clicked.connect(self.open_commands_requested.emit)
        layout.addWidget(button)
        note = QLabel(
            "Поддерживаются фразы, глобальные хоткеи, cron, запуск Dekstor и события. "
            "Опасные действия требуют подтверждения."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        self._add_page("Команды", _scrollable(page))

    def _build_journal_section(self) -> None:
        page, layout = _section(
            "Журнал команд",
            "Последние команды: что услышал Dekstor, с каким окном работал, кто спланировал действие и чем всё закончилось.",
        )
        note = QLabel(
            "Журнал хранится в памяти текущего запуска. Полные технические записи остаются в лог-файле."
        )
        note.setObjectName("Small")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.journal_text = QPlainTextEdit()
        self.journal_text.setReadOnly(True)
        self.journal_text.setPlaceholderText("Пока команд не было.")
        self.journal_text.setMinimumHeight(360)
        layout.addWidget(self.journal_text, 1)
        row = QHBoxLayout()
        refresh = ghost_button("Обновить", "refresh")
        refresh.clicked.connect(self._refresh_journal)
        row.addWidget(refresh)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        self._refresh_journal()
        self._add_page("Журнал", _scrollable(page))

    def _refresh_journal(self) -> None:
        text_edit = getattr(self, "journal_text", None)
        if text_edit is None:
            return
        rows: list[dict[str, Any]] = []
        try:
            if callable(self._journal_provider):
                rows = list(self._journal_provider() or [])
        except Exception as exc:
            log.debug("Journal refresh failed: %s", exc)
            rows = []
        lines: list[str] = []
        for item in rows:
            marker = "✓" if item.get("success") else "✗"
            lines.append(
                f"{item.get('when', '')}  {marker}  {item.get('text', '')}\n"
                f"  окно: {item.get('target') or 'не определено'}\n"
                f"  планировщик: {item.get('planner', '')} · {item.get('trigger', '')}\n"
                f"  результат: {item.get('outcome', '')}"
            )
            steps = item.get("steps") or []
            if steps:
                lines.append("  шаги: " + "; ".join(str(step) for step in steps))
            if item.get("error"):
                lines.append("  ошибка: " + str(item["error"]))
            lines.append("")
        text_edit.setPlainText("\n".join(lines).strip() or "Пока команд не было.")

    def _build_scenarios_section(self) -> None:
        page, layout = _section(
            "Сценарии",
            "Сценарии объединяют команды, условия, задержки и вложенные шаги.",
        )
        count = len(self.store.scenarios.list()) if self.store is not None else 0
        layout.addWidget(QLabel(f"Сохранено сценариев: {count}"))
        button = primary_button("Открыть конструктор сценариев", "scenario")
        button.clicked.connect(self.open_scenarios_requested.emit)
        layout.addWidget(button)
        note = QLabel(
            "Готовые шаблоны «Работа», «Утро», «Игры» и «Ночь» ждут включения в разделе «Сценарии». "
            "Экспорт и импорт выполняются в JSON."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        self._add_page("Сценарии", _scrollable(page))

    # ------------------------------------------------------------------
    # Integrations
    # ------------------------------------------------------------------
    def _build_integrations(self) -> None:
        page, layout = _section("Интеграции", "Браузер по умолчанию, OBS, Discord/Яндекс Музыка и собственные приложения.")
        form = QFormLayout()
        form.setSpacing(9)
        self.browser_combo = QComboBox()
        self.browser_combo.addItem("Браузер по умолчанию Windows", "")
        for browser in self.app_manager.browsers():
            self.browser_combo.addItem(browser["name"].title(), browser["name"])
        form.addRow("Браузер", self.browser_combo)
        detected = self.app_manager.default_browser()
        detect_label = QLabel(f"Windows по умолчанию: {detected or 'не определён'}")
        detect_label.setObjectName("Small")
        form.addRow("", detect_label)
        self.obs_host = QLineEdit()
        self.obs_port = QSpinBox()
        self.obs_port.setRange(1, 65535)
        self.obs_password = QLineEdit()
        self.obs_password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("OBS WebSocket host", self.obs_host)
        form.addRow("OBS порт", self.obs_port)
        form.addRow("OBS пароль", self.obs_password)
        self.discord_mute = QLineEdit()
        self.discord_deafen = QLineEdit()
        self.yandex_music_hotkey = QLineEdit()
        form.addRow("Discord: микрофон", self.discord_mute)
        form.addRow("Discord: звук", self.discord_deafen)
        form.addRow("Яндекс Музыка: play/pause", self.yandex_music_hotkey)
        music_note = QLabel(
            "Яндекс Музыка открывается в установленном клиенте или в браузере; "
            "медиа-клавиша управляет текущим плеером. Можно указать свой хоткей."
        )
        music_note.setObjectName("Small")
        music_note.setWordWrap(True)
        form.addRow("", music_note)
        layout.addLayout(form)

        apps_group = QGroupBox("Мои приложения")
        apps_layout = QVBoxLayout(apps_group)
        self.apps_table = QTableWidget(0, 3)
        self.apps_table.setHorizontalHeaderLabels(["Название", "Путь к .exe", "Алиасы"])
        self.apps_table.horizontalHeader().setStretchLastSection(True)
        self.apps_table.verticalHeader().setVisible(False)
        self.apps_table.setMaximumHeight(180)
        apps_layout.addWidget(self.apps_table)
        add_form = QHBoxLayout()
        self.app_name = QLineEdit()
        self.app_name.setPlaceholderText("Название")
        self.app_path = QLineEdit()
        self.app_path.setPlaceholderText("C:\\Program Files\\App\\app.exe")
        self.app_aliases = QLineEdit()
        self.app_aliases.setPlaceholderText("алиасы через запятую")
        browse = ghost_button("Выбрать", "download")
        browse.clicked.connect(self._browse_app)
        add = ghost_button("Добавить", "plus")
        add.clicked.connect(self._add_app)
        remove = ghost_button("Удалить", "trash")
        remove.clicked.connect(self._remove_app)
        add_form.addWidget(self.app_name)
        add_form.addWidget(self.app_path, 1)
        add_form.addWidget(self.app_aliases)
        add_form.addWidget(browse)
        add_form.addWidget(add)
        add_form.addWidget(remove)
        apps_layout.addLayout(add_form)
        layout.addWidget(apps_group)

        sites_group = QGroupBox("Мои сайты и поисковые шорткаты")
        sites_layout = QVBoxLayout(sites_group)
        self.sites_table = QTableWidget(0, 3)
        self.sites_table.setHorizontalHeaderLabels(["Название", "URL", "Алиасы"])
        self.sites_table.horizontalHeader().setStretchLastSection(True)
        self.sites_table.verticalHeader().setVisible(False)
        self.sites_table.setMaximumHeight(160)
        sites_layout.addWidget(self.sites_table)
        site_form = QHBoxLayout()
        self.site_name = QLineEdit()
        self.site_name.setPlaceholderText("Название")
        self.site_url = QLineEdit()
        self.site_url.setPlaceholderText("https://example.com/?q={query}")
        self.site_aliases = QLineEdit()
        self.site_aliases.setPlaceholderText("алиасы через запятую")
        add_site = ghost_button("Добавить", "plus")
        add_site.clicked.connect(self._add_site)
        remove_site = ghost_button("Удалить", "trash")
        remove_site.clicked.connect(self._remove_site)
        site_form.addWidget(self.site_name)
        site_form.addWidget(self.site_url, 1)
        site_form.addWidget(self.site_aliases)
        site_form.addWidget(add_site)
        site_form.addWidget(remove_site)
        sites_layout.addLayout(site_form)
        layout.addWidget(sites_group)
        layout.addStretch(1)
        self._add_page("Интеграции", _scrollable(page))

    def _add_site(self) -> None:
        name = self.site_name.text().strip()
        url = self.site_url.text().strip()
        aliases = [item.strip() for item in self.site_aliases.text().split(",") if item.strip()]
        if not name or not url:
            QMessageBox.information(self, "Сайты", "Укажите название и URL.")
            return
        if not url.lower().startswith(("http://", "https://")):
            QMessageBox.warning(self, "Сайты", "URL должен начинаться с http:// или https://")
            return
        try:
            self.store.sites.upsert(SiteEntry(name=name, url=url, aliases=aliases))
        except Exception as exc:
            QMessageBox.warning(self, "Сайты", str(exc))
            return
        self.site_name.clear()
        self.site_url.clear()
        self.site_aliases.clear()
        self._refresh_sites()

    def _remove_site(self) -> None:
        row = self.sites_table.currentRow()
        if row < 0:
            return
        item = self.sites_table.item(row, 0)
        if item is None:
            return
        site_id = item.data(Qt.ItemDataRole.UserRole)
        if site_id is not None:
            self.store.sites.delete(int(site_id))
            self._refresh_sites()

    def _refresh_sites(self) -> None:
        if self.store is None:
            return
        sites = self.store.sites.list()
        self.sites_table.setRowCount(len(sites))
        for row, site in enumerate(sites):
            name = QTableWidgetItem(site.name)
            name.setData(Qt.ItemDataRole.UserRole, site.id)
            self.sites_table.setItem(row, 0, name)
            self.sites_table.setItem(row, 1, QTableWidgetItem(site.url))
            self.sites_table.setItem(row, 2, QTableWidgetItem(", ".join(site.aliases)))

    def _browse_app(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Приложение", "", "Программы (*.exe)")
        if path:
            self.app_path.setText(path)
            if not self.app_name.text():
                self.app_name.setText(Path(path).stem)

    def _add_app(self) -> None:
        name = self.app_name.text().strip()
        path = self.app_path.text().strip()
        aliases = [item.strip() for item in self.app_aliases.text().split(",") if item.strip()]
        if not name or not path:
            QMessageBox.information(self, "Приложения", "Укажите название и путь к .exe.")
            return
        if not Path(path).is_file():
            QMessageBox.warning(self, "Приложения", "Файл не найден.")
            return
        try:
            self.app_manager.apps_repo.upsert(AppEntry(name=name, path=path, aliases=aliases))
        except Exception as exc:
            QMessageBox.warning(self, "Приложения", str(exc))
            return
        self.app_name.clear()
        self.app_path.clear()
        self.app_aliases.clear()
        self._refresh_apps()
        self.apps_changed.emit()

    def _remove_app(self) -> None:
        row = self.apps_table.currentRow()
        if row < 0:
            return
        item = self.apps_table.item(row, 0)
        if item is None:
            return
        app_id = item.data(Qt.ItemDataRole.UserRole)
        if app_id is not None:
            self.app_manager.apps_repo.delete(int(app_id))
            self._refresh_apps()
            self.apps_changed.emit()

    def _refresh_apps(self) -> None:
        apps = self.app_manager.apps_repo.list() if self.app_manager.apps_repo else []
        self.apps_table.setRowCount(len(apps))
        for row, app in enumerate(apps):
            name = QTableWidgetItem(app.name)
            name.setData(Qt.ItemDataRole.UserRole, app.id)
            self.apps_table.setItem(row, 0, name)
            self.apps_table.setItem(row, 1, QTableWidgetItem(app.path))
            self.apps_table.setItem(row, 2, QTableWidgetItem(", ".join(app.aliases)))

    # ------------------------------------------------------------------
    # Privacy
    # ------------------------------------------------------------------
    def _build_privacy(self) -> None:
        page, layout = _section("Приватность", "История и данные остаются на этом компьютере. Телеметрии нет.")
        self.history_check = QCheckBox("Хранить историю чата локально")
        self.logs_check = QCheckBox("Хранить журнал действий в SQLite")
        self.telemetry_label = QLabel("Телеметрия отключена и не отправляется.")
        self.telemetry_label.setObjectName("Small")
        layout.addWidget(self.history_check)
        layout.addWidget(self.logs_check)
        layout.addWidget(self.telemetry_label)
        actions = QHBoxLayout()
        clear_chat = ghost_button("Очистить историю чата", "trash")
        clear_chat.clicked.connect(self._clear_chat)
        clear_logs = ghost_button("Очистить журнал", "trash")
        clear_logs.clicked.connect(self._clear_logs)
        reset = ghost_button("Сбросить настройки", "refresh")
        reset.clicked.connect(self._reset_settings)
        actions.addWidget(clear_chat)
        actions.addWidget(clear_logs)
        actions.addWidget(reset)
        actions.addStretch(1)
        layout.addLayout(actions)
        export = ghost_button("Экспорт настроек", "download")
        export.clicked.connect(self._export_settings)
        import_button = ghost_button("Импорт настроек", "upload")
        import_button.clicked.connect(self._import_settings)
        row = QHBoxLayout()
        row.addWidget(export)
        row.addWidget(import_button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addSpacing(18)
        danger = QGroupBox("Удаление данных")
        danger_layout = QVBoxLayout(danger)
        note = QLabel(
            "Удаляет историю чата, журналы, пользовательские команды и сценарии, а также сохранённый API-ключ. "
            "Приложение будет закрыто."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        danger_layout.addWidget(note)
        delete_all = QPushButton("Удалить все данные Dekstor")
        delete_all.setProperty("role", "danger")
        delete_all.clicked.connect(self._delete_all)
        danger_layout.addWidget(delete_all)
        layout.addWidget(danger)
        layout.addStretch(1)
        self._add_page("Приватность", _scrollable(page))

    def _clear_chat(self) -> None:
        count = self._store_chat_count()
        if count == 0:
            QMessageBox.information(self, "История", "История чата уже пуста.")
            return
        if QMessageBox.question(self, "История", f"Удалить сообщений: {count}?") == QMessageBox.StandardButton.Yes:
            if self.store is not None:
                self.store.chat.clear()
            self.clear_chat_requested.emit()
            self.status_label.setText("История чата очищена.")

    def _clear_logs(self) -> None:
        if self.store is not None:
            self.store.logs.clear()
        QMessageBox.information(self, "Журнал", "Журнал действий очищен.")

    def _reset_settings(self) -> None:
        if QMessageBox.question(self, "Сброс", "Сбросить все настройки к значениям по умолчанию?") == QMessageBox.StandardButton.Yes:
            self.config = AppConfig()
            self._load(self.config)
            self.status_label.setText("Настройки сброшены. Нажмите «Сохранить».")

    def _export_settings(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт настроек", "dekstor-settings.json", "JSON (*.json)")
        if not path:
            return
        self.config_store.export_to(Path(path))
        self.status_label.setText("Настройки экспортированы (без API-ключа).")

    def _import_settings(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт настроек", "", "JSON (*.json)")
        if not path:
            return
        try:
            imported = self.config_store.import_from(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Импорт", str(exc))
            return
        self.config = imported
        self._load(imported)
        self.status_label.setText("Настройки импортированы. Нажмите «Сохранить».")

    def _delete_all(self) -> None:
        if (
            QMessageBox.warning(
                self,
                "Удалить все данные",
                "Это действие необратимо. Удалить историю, команды, сценарии и API-ключ?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.delete_all_requested.emit()
            self.accept()

    def _store_chat_count(self) -> int:
        if self.store is None:
            return 0
        try:
            return self.store.chat.count()
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # About
    # ------------------------------------------------------------------
    def _build_about(self) -> None:
        page, layout = _section("О программе", "Dekstor 2.2 — локальный голосовой помощник для Windows.")
        logo = QLabel()
        logo.setPixmap(make_icon("spark", "#31d6ff", 56).pixmap(56, 56))
        layout.addWidget(logo)
        version = QLabel(f"Версия {VERSION}")
        version.setObjectName("Subtitle")
        layout.addWidget(version)
        description = QLabel(
            "Windows 10 21H2+ / Windows 11 x64. Python 3.11+, PySide6, SQLite, Vosk, DeepSeek. "
            "Опасные системные действия требуют подтверждения."
        )
        description.setObjectName("Muted")
        description.setWordWrap(True)
        layout.addWidget(description)
        links = QHBoxLayout()
        project = ghost_button("GitHub проекта", "globe")
        project.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(PROJECT_URL)))
        releases = ghost_button("Релизы / обновления", "download")
        releases.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_RELEASES_URL)))
        links.addWidget(project)
        links.addWidget(releases)
        links.addStretch(1)
        layout.addLayout(links)
        self.update_button = primary_button("Проверить обновления", "refresh")
        self.update_button.clicked.connect(self._check_updates)
        layout.addWidget(self.update_button)
        self.update_status = QLabel("Проверка выполняется через GitHub Releases; автоматическая установка не включена.")
        self.update_status.setObjectName("Small")
        self.update_status.setWordWrap(True)
        layout.addWidget(self.update_status)
        layout.addStretch(1)
        self._add_page("О программе", _scrollable(page))

    def _check_updates(self) -> None:
        if self.runtime is None:
            self.update_status.setText("Проверка невозможна без фонового runtime. Открываю страницу релизов.")
            QDesktopServices.openUrl(QUrl(GITHUB_RELEASES_URL))
            return
        self.update_button.setEnabled(False)
        self.update_status.setText("Проверяю GitHub Releases…")
        service = UpdateService()
        future = self.runtime.submit(service.check())

        def done(fut) -> None:
            try:
                info = fut.result()
                self.update_check_finished.emit(info.available, info.message, info.url)
            except Exception as exc:
                self.update_check_finished.emit(False, f"Ошибка проверки: {exc}", GITHUB_RELEASES_URL)

        future.add_done_callback(done)

    def _on_update_check_finished(self, available: bool, message: str, url: str) -> None:
        self.update_button.setEnabled(True)
        self.update_status.setText(message)
        if available:
            answer = QMessageBox.question(
                self,
                "Доступно обновление",
                message + "\n\nОткрыть страницу загрузки?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                QDesktopServices.openUrl(QUrl(url or GITHUB_RELEASES_URL))

    # ------------------------------------------------------------------
    # Load / save
    # ------------------------------------------------------------------
    def _load(self, config: AppConfig) -> None:
        general = config.general
        index = self.theme_combo.findData(general.theme)
        self.theme_combo.setCurrentIndex(max(0, index))
        self._accent = general.accent_color
        self._update_accent_button()
        self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(general.language)))
        self.autostart_check.setChecked(self.autostart.is_enabled() if self.autostart else general.autostart)
        self.autostart_status.setText(
            "Автозапуск включён в реестре Windows." if self.autostart and self.autostart.is_enabled()
            else "Автозапуск выключен."
        )
        self.close_tray_check.setChecked(general.close_to_tray)
        self.minimize_tray_check.setChecked(general.minimize_to_tray)
        self.start_minimized_check.setChecked(general.start_minimized)
        self.animations_check.setChecked(general.animations)
        self.confirm_check.setChecked(general.confirm_dangerous)
        self.notify_check.setChecked(general.show_tray_notifications)
        self.updates_check.setChecked(general.check_updates)
        self.ptt_hotkey.setText(general.hotkey_ptt)
        self.command_hotkey.setText(general.hotkey_command)
        self.window_hotkey.setText(general.hotkey_window)
        self.voice_hotkey.setText(general.hotkey_voice_toggle)
        self._refresh_quick_actions_list(
            list(getattr(general, "quick_actions", DEFAULT_QUICK_ACTIONS))
        )

        voice = config.voice
        self.wake_check.setChecked(voice.wake_word_enabled)
        self.barge_in_check.setChecked(voice.barge_in_enabled)
        self.wake_words.setText(", ".join(voice.wake_words))
        self.stt_path_edit.setText(voice.stt_model_path)
        self.sensitivity.setValue(int(voice.input_sensitivity * 100))
        self._refresh_devices()
        device_index = self.device_combo.findData(voice.input_device)
        if device_index >= 0:
            self.device_combo.setCurrentIndex(device_index)
        self.tts_enabled_check.setChecked(voice.tts_enabled)
        engine_index = self.tts_engine.findData(voice.tts_engine)
        self.tts_engine.setCurrentIndex(max(0, engine_index))
        self.piper_exe.setText(getattr(voice, "piper_exe", ""))
        self.piper_model.setText(getattr(voice, "piper_model", ""))
        self._refresh_voices()
        gender_index = self.tts_gender.findData(voice.tts_gender)
        self.tts_gender.setCurrentIndex(max(0, gender_index))
        if voice.tts_voice:
            index = self.tts_voice.findText(voice.tts_voice)
            if index >= 0:
                self.tts_voice.setCurrentIndex(index)
            else:
                self.tts_voice.setCurrentText(voice.tts_voice)
        self.tts_rate.setValue(voice.tts_rate)
        self.tts_volume.setValue(int(voice.tts_volume * 100))
        self.tts_pitch.setValue(voice.tts_pitch)
        self.auto_gain_check.setChecked(getattr(voice, "auto_gain", True))
        self.speak_ai_check.setChecked(voice.speak_ai_replies)
        self.speak_confirm_check.setChecked(voice.speak_confirmations)
        self._set_custom_phrases(voice.custom_phrases)

        ai = config.ai
        self.api_key.setText(self._initial_key)
        provider_index = self.ai_provider.findData(getattr(ai, "provider", "deepseek"))
        self.ai_provider.setCurrentIndex(max(0, provider_index))
        self.ollama_url.setText(getattr(ai, "ollama_url", "http://127.0.0.1:11434"))
        self.ollama_model.setCurrentText(getattr(ai, "ollama_model", "gemma4:e2b"))
        self.ollama_vision_model.setCurrentText(getattr(ai, "ollama_vision_model", "gemma4:e2b"))
        self.fallback_check.setChecked(getattr(ai, "fallback_to_deepseek", True))
        self.cloud_vision_check.setChecked(getattr(ai, "allow_cloud_vision", False))
        self.control_check.setChecked(getattr(ai, "computer_control_enabled", False))
        self._ai_provider_changed()
        self.ai_model.setCurrentIndex(max(0, self.ai_model.findData(ai.model)))
        self.system_prompt.setPlainText(ai.system_prompt)
        self.context_messages.setValue(ai.context_messages)
        self.temperature.setValue(ai.temperature)
        self.ai_timeout.setValue(ai.timeout_seconds)
        self.api_base.setText(ai.api_base)
        self.stream_check.setChecked(ai.stream)
        self.tools_check.setChecked(ai.enable_scenario_tools)

        integrations = config.integrations
        browser_index = self.browser_combo.findData(integrations.default_browser)
        self.browser_combo.setCurrentIndex(max(0, browser_index))
        self.obs_host.setText(integrations.obs_host)
        self.obs_port.setValue(integrations.obs_port)
        self.obs_password.setText(integrations.obs_password)
        self.discord_mute.setText(integrations.discord_mute_hotkey)
        self.discord_deafen.setText(integrations.discord_deafen_hotkey)
        self.yandex_music_hotkey.setText(integrations.yandex_music_play_hotkey)
        self._refresh_apps()
        self._refresh_sites()

        connectors = config.connectors
        self.connectors_news_check.setChecked(connectors.news_enabled)
        self.news_feeds.setPlainText("\n".join(connectors.news_feeds))
        self.news_limit.setValue(connectors.news_limit)
        self.weather_check.setChecked(connectors.weather_enabled)
        self.weather_city.setText(connectors.weather_city)
        self.connectors_email_check.setChecked(connectors.email_enabled)
        self.email_limit.setValue(connectors.email_limit)
        self.email_days.setValue(connectors.email_days)
        self.email_unread_check.setChecked(connectors.email_unread_only)
        self._email_accounts = [account.model_dump() for account in connectors.email_accounts]
        self._refresh_email_table()
        self.connectors_steam_check.setChecked(connectors.steam_enabled)
        self.steam_deals_check.setChecked(getattr(connectors, "steam_deals_enabled", True))
        self.steam_deals_limit.setValue(getattr(connectors, "steam_deals_limit", 3))
        self.steam_id.setText(connectors.steam_id)
        self.steam_limit.setValue(connectors.steam_limit)
        saved_key = self.connectors.steam_key()
        self._steam_key_saved = bool(saved_key)
        self.steam_key.clear()
        self.steam_key.setPlaceholderText(
            "Ключ сохранён в Credential Manager. Оставьте пустым, чтобы не менять."
            if saved_key
            else "Вставьте Steam Web API key"
        )
        self.digest_on_start_check.setChecked(connectors.digest_on_start)
        self._last_digest_date = connectors.last_digest_date
        self.digest_last_label.setText(
            f"Последняя сводка: {connectors.last_digest_date}"
            if connectors.last_digest_date
            else "Сводка ещё не собиралась."
        )

        operator = getattr(config, "operator", None)
        if operator is not None:
            self.operator_enabled_check.setChecked(bool(getattr(operator, "enabled", True)))
            provider_index = self.operator_provider_combo.findData(
                getattr(operator, "provider", "deepseek")
            )
            self.operator_provider_combo.setCurrentIndex(max(0, provider_index))
            mode_index = self.operator_mode_combo.findData(getattr(operator, "mode", "manage"))
            self.operator_mode_combo.setCurrentIndex(max(0, mode_index))
            self.operator_private_capture_check.setChecked(
                bool(getattr(operator, "private_capture", False))
            )
            engine_index = self.operator_engine_combo.findData(
                getattr(operator, "web_engine", "google")
            )
            self.operator_engine_combo.setCurrentIndex(max(0, engine_index))
            speed_index = self.agent_speed_combo.findData(
                getattr(operator, "agent_action_speed", "balanced")
            )
            self.agent_speed_combo.setCurrentIndex(max(0, speed_index))
            self.agent_instructions_edit.setPlainText(
                str(getattr(operator, "agent_custom_instructions", "") or "")
            )
            self.agent_default_check.setChecked(bool(getattr(operator, "agent_default", True)))
            self.agent_local_helper_check.setChecked(
                bool(getattr(operator, "agent_local_helper", False))
            )

        remote = config.remote
        self.remote_enabled_check.setChecked(remote.enabled)
        self.remote_vk_community_id.setText(str(remote.vk_community_id or ""))
        self.remote_vk_allowed_user_id.setText(
            str(remote.vk_allowed_user_id or "") if remote.vk_allowed_user_id else ""
        )
        saved_token = ""
        if self.secret_store is not None:
            try:
                saved_token = self.secret_store.get_secret(KEYRING_REMOTE_VK_TOKEN) or ""
            except Exception:
                saved_token = ""
        self._remote_token_saved = bool(saved_token)
        self.remote_vk_token.clear()
        self.remote_vk_token.setPlaceholderText(
            "Токен сохранён в Credential Manager. Оставьте пустым, чтобы не менять."
            if saved_token
            else "Токен сообщества (ключ доступа)"
        )
        self.remote_token_clear_check.setChecked(False)
        self._refresh_remote_labels()

        self.history_check.setChecked(config.privacy.store_chat_history)
        self.logs_check.setChecked(config.privacy.store_action_logs)

    def _collect(self) -> dict[str, Any]:
        custom = self._custom_phrases()
        wake_words = [word.strip() for word in self.wake_words.text().split(",") if word.strip()]
        return {
            "general": {
                "theme": self.theme_combo.currentData(),
                "language": self.language_combo.currentData(),
                "accent_color": self._accent,
                "autostart": self.autostart_check.isChecked(),
                "start_minimized": self.start_minimized_check.isChecked(),
                "minimize_to_tray": self.minimize_tray_check.isChecked(),
                "close_to_tray": self.close_tray_check.isChecked(),
                "animations": self.animations_check.isChecked(),
                "confirm_dangerous": self.confirm_check.isChecked(),
                "hotkey_ptt": self.ptt_hotkey.text().strip(),
                "hotkey_command": self.command_hotkey.text().strip(),
                "hotkey_window": self.window_hotkey.text().strip(),
                "hotkey_voice_toggle": self.voice_hotkey.text().strip(),
                "show_tray_notifications": self.notify_check.isChecked(),
                "check_updates": self.updates_check.isChecked(),
                "quick_actions": [
                    item.data(Qt.ItemDataRole.UserRole)
                    for row in range(self.quick_actions_list.count())
                    for item in [self.quick_actions_list.item(row)]
                    if item is not None and item.checkState() == Qt.CheckState.Checked
                ],
            },
            "voice": {
                "input_device": self.device_combo.currentData() or "",
                "input_sensitivity": self.sensitivity.value() / 100,
                "wake_word_enabled": self.wake_check.isChecked(),
                "wake_words": wake_words,
                "barge_in_enabled": self.barge_in_check.isChecked(),
                "stt_model_path": self.stt_path_edit.text().strip(),
                "tts_enabled": self.tts_enabled_check.isChecked(),
                "tts_engine": self.tts_engine.currentData(),
                "piper_exe": self.piper_exe.text().strip(),
                "piper_model": self.piper_model.text().strip(),
                "auto_gain": self.auto_gain_check.isChecked(),
                "tts_gender": self.tts_gender.currentData(),
                "tts_voice": self.tts_voice.currentText(),
                "tts_rate": self.tts_rate.value(),
                "tts_volume": self.tts_volume.value() / 100,
                "tts_pitch": self.tts_pitch.value(),
                "speak_ai_replies": self.speak_ai_check.isChecked(),
                "speak_confirmations": self.speak_confirm_check.isChecked(),
                "custom_phrases": custom,
            },
            "ai": {
                "provider": self.ai_provider.currentData(),
                "ollama_url": self.ollama_url.text().strip() or "http://127.0.0.1:11434",
                "ollama_model": self.ollama_model.currentText().strip() or "gemma4:e2b",
                "ollama_vision_model": self.ollama_vision_model.currentText().strip() or "gemma4:e2b",
                "fallback_to_deepseek": self.fallback_check.isChecked(),
                "allow_cloud_vision": self.cloud_vision_check.isChecked(),
                "computer_control_enabled": self.control_check.isChecked(),
                "model": self.ai_model.currentData(),
                "system_prompt": self.system_prompt.toPlainText().strip(),
                "context_messages": self.context_messages.value(),
                "temperature": self.temperature.value(),
                "api_base": self.api_base.text().strip() or "https://api.deepseek.com",
                "timeout_seconds": self.ai_timeout.value(),
                "stream": self.stream_check.isChecked(),
                "enable_scenario_tools": self.tools_check.isChecked(),
            },
            "integrations": {
                "default_browser": self.browser_combo.currentData() or "",
                "obs_host": self.obs_host.text().strip() or "127.0.0.1",
                "obs_port": self.obs_port.value(),
                "obs_password": self.obs_password.text(),
                "discord_mute_hotkey": self.discord_mute.text().strip(),
                "discord_deafen_hotkey": self.discord_deafen.text().strip(),
                "yandex_music_play_hotkey": self.yandex_music_hotkey.text().strip(),
            },
            "connectors": {
                "news_enabled": self.connectors_news_check.isChecked(),
                "news_feeds": [
                    line.strip()
                    for line in self.news_feeds.toPlainText().splitlines()
                    if line.strip().startswith(("http://", "https://"))
                ],
                "news_limit": self.news_limit.value(),
                "weather_enabled": self.weather_check.isChecked(),
                "weather_city": self.weather_city.text().strip(),
                "email_enabled": self.connectors_email_check.isChecked(),
                "email_accounts": list(self._email_accounts),
                "email_limit": self.email_limit.value(),
                "email_days": self.email_days.value(),
                "email_unread_only": self.email_unread_check.isChecked(),
                "steam_enabled": self.connectors_steam_check.isChecked(),
                "steam_id": self.steam_id.text().strip(),
                "steam_limit": self.steam_limit.value(),
                "steam_deals_enabled": self.steam_deals_check.isChecked(),
                "steam_deals_limit": self.steam_deals_limit.value(),
                "digest_on_start": self.digest_on_start_check.isChecked(),
                "last_digest_date": self._last_digest_date,
            },
            "operator": {
                "enabled": self.operator_enabled_check.isChecked(),
                "provider": self.operator_provider_combo.currentData() or "deepseek",
                "mode": self.operator_mode_combo.currentData() or "manage",
                "private_capture": self.operator_private_capture_check.isChecked(),
                "web_engine": self.operator_engine_combo.currentData() or "google",
                "agent_default": self.agent_default_check.isChecked(),
                "agent_local_helper": self.agent_local_helper_check.isChecked(),
                "agent_action_speed": self.agent_speed_combo.currentData() or "balanced",
                "agent_custom_instructions": self.agent_instructions_edit.toPlainText().strip(),
            },
            "remote": {
                "enabled": self.remote_enabled_check.isChecked(),
                "vk_community_id": _parse_nonnegative_int(
                    self.remote_vk_community_id.text(), "ID сообщества VK"
                ),
                "vk_allowed_user_id": _parse_nonnegative_int(
                    self.remote_vk_allowed_user_id.text(), "Разрешённый VK ID"
                ),
                "vk_api_version": "5.199",
                "confirm_dangerous": True,
            },
            "privacy": {
                "store_chat_history": self.history_check.isChecked(),
                "store_action_logs": self.logs_check.isChecked(),
                "telemetry_enabled": False,
            },
        }

    def _accept(self) -> None:
        try:
            values = self._collect()
            config = self.config.merged_with(values)
        except Exception as exc:
            QMessageBox.warning(self, "Проверьте настройки", str(exc))
            return
        key = self.api_key.text().strip()
        key_warning = ""
        if key != self._initial_key:
            try:
                if key:
                    self.secret_store.set_api_key(key)
                else:
                    self.secret_store.delete_api_key()
                self._initial_key = key
            except SecretStorageError as exc:
                key_warning = str(exc)
        steam_key = self.steam_key.text().strip()
        if steam_key and self.secret_store is not None:
            try:
                self.connectors.set_steam_key(steam_key)
                self._steam_key_saved = True
            except Exception as exc:
                key_warning = (key_warning + f" Steam-ключ не сохранён: {exc}").strip()
        vk_token = self.remote_vk_token.text().strip()
        if self.secret_store is not None:
            try:
                if self.remote_token_clear_check.isChecked():
                    self.secret_store.delete_secret(KEYRING_REMOTE_VK_TOKEN)
                    self._remote_token_saved = False
                elif vk_token:
                    self.secret_store.set_secret(KEYRING_REMOTE_VK_TOKEN, vk_token)
                    self._remote_token_saved = True
            except Exception as exc:
                key_warning = (key_warning + f" Токен VK не сохранён: {exc}").strip()
        try:
            if self.autostart is not None:
                ok = self.autostart.apply(config.general.autostart)
                if not ok and config.general.autostart:
                    key_warning = (key_warning + " Не удалось записать автозапуск в реестр.").strip()
        except Exception as exc:
            key_warning = (key_warning + f" Автозапуск: {exc}").strip()
        self.result_config = config
        if key_warning:
            QMessageBox.warning(self, "Настройки сохранены с замечанием", key_warning)
        self.accept()
