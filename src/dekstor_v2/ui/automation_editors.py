"""Visual and JSON editors for commands and scenarios."""

from __future__ import annotations

import json
import shlex
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.models import (
    ActionSpec,
    ActionType,
    Scenario,
    TriggerSpec,
    TriggerType,
    UserCommand,
    actions_to_payload,
    parse_actions_payload,
    validate_action,
    validate_actions,
)
from ..nlp.normalizer import normalize, split_triggers
from .action_meta import (
    ACTION_HINTS,
    ACTION_LABELS,
    APP_ACTIONS,
    DEFAULT_PARAMS,
    SYSTEM_OPERATIONS,
    action_summary,
)
from .icons import make_icon
from .widgets import icon_button, primary_button

TRIGGER_LABELS = {
    TriggerType.PHRASE: "Голосовая фраза",
    TriggerType.HOTKEY: "Горячая клавиша",
    TriggerType.SCHEDULE: "Расписание (cron)",
    TriggerType.APP_START: "Запуск Dekstor",
    TriggerType.EVENT: "Событие Windows",
    TriggerType.MANUAL: "Только вручную",
}


def _mono_font() -> QFontDatabase:
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)


class TriggerEditor(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        self.type_combo = QComboBox()
        for trigger_type in (
            TriggerType.PHRASE,
            TriggerType.HOTKEY,
            TriggerType.SCHEDULE,
            TriggerType.APP_START,
            TriggerType.EVENT,
            TriggerType.MANUAL,
        ):
            self.type_combo.addItem(TRIGGER_LABELS[trigger_type], trigger_type)
        form.addRow("Триггер", self.type_combo)
        self.stack = QStackedWidget()
        self.phrase = QLineEdit()
        self.phrase.setPlaceholderText("например: танки; открой танки; запусти танки")
        self.hotkey = QLineEdit()
        self.hotkey.setPlaceholderText("например: ctrl+alt+w")
        self.cron = QLineEdit()
        self.cron.setPlaceholderText("например: 0 9 * * 1-5")
        self.event = QLineEdit()
        self.event.setPlaceholderText("startup / unlock / lock")
        self.none_label = QLabel("Триггер не нужен — запуск из списка или из ИИ.")
        self.none_label.setObjectName("Muted")
        self.stack.addWidget(self.phrase)
        self.stack.addWidget(self.hotkey)
        self.stack.addWidget(self.cron)
        self.stack.addWidget(self.event)
        self.stack.addWidget(self.none_label)
        form.addRow("Значение", self.stack)
        layout.addLayout(form)
        self.hint = QLabel("Фраза срабатывает после распознавания или ввода в чат.")
        self.hint.setObjectName("Small")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        self._on_type_changed()

    def _on_type_changed(self) -> None:
        trigger_type = self.type_combo.currentData()
        mapping = {
            TriggerType.PHRASE: (0, "Можно указать несколько фраз через точку с запятой: «танки; открой танки»."),
            TriggerType.HOTKEY: (1, "Глобальная комбинация Windows, например ctrl+alt+w."),
            TriggerType.SCHEDULE: (2, "Cron из 5 полей: минута час день месяц день_недели. Часовой пояс: локальный."),
            TriggerType.EVENT: (3, "События: startup (запуск приложения), lock/unlock (сеанс Windows)."),
            TriggerType.APP_START: (4, "Сценарий выполнится один раз при запуске Dekstor."),
            TriggerType.MANUAL: (4, "Запускается только кнопкой «Выполнить»."),
        }
        index, hint = mapping.get(trigger_type, (4, ""))
        self.stack.setCurrentIndex(index)
        self.hint.setText(hint)

    def set_trigger(self, trigger: TriggerSpec) -> None:
        index = self.type_combo.findData(trigger.type)
        if index >= 0:
            self.type_combo.setCurrentIndex(index)
        value = trigger.value or ""
        if trigger.type == TriggerType.HOTKEY:
            self.hotkey.setText(trigger.hotkey or value)
        elif trigger.type == TriggerType.SCHEDULE:
            self.cron.setText(trigger.cron or value)
        elif trigger.type == TriggerType.EVENT:
            self.event.setText(trigger.event or value)
        else:
            self.phrase.setText(value)

    def trigger_type(self) -> TriggerType:
        return self.type_combo.currentData()

    def value(self) -> str:
        trigger_type = self.trigger_type()
        if trigger_type == TriggerType.PHRASE:
            return "; ".join(split_triggers(self.phrase.text()))
        if trigger_type == TriggerType.HOTKEY:
            return self.hotkey.text().strip().lower()
        if trigger_type == TriggerType.SCHEDULE:
            return self.cron.text().strip()
        if trigger_type == TriggerType.EVENT:
            return self.event.text().strip().lower()
        return ""

    def trigger(self) -> TriggerSpec:
        trigger_type = self.trigger_type()
        value = self.value()
        return TriggerSpec(
            type=trigger_type,
            value=value,
            hotkey=value if trigger_type == TriggerType.HOTKEY else None,
            cron=value if trigger_type == TriggerType.SCHEDULE else None,
            event=value if trigger_type == TriggerType.EVENT else None,
        )

    def validate(self) -> list[str]:
        trigger_type = self.trigger_type()
        value = self.value()
        if trigger_type in {TriggerType.PHRASE, TriggerType.HOTKEY, TriggerType.EVENT} and not value:
            return ["Заполните значение триггера"]
        if trigger_type == TriggerType.SCHEDULE:
            if len(value.split()) != 5:
                return ["Cron должен содержать 5 полей: минута час день месяц день_недели"]
        return []


class ActionEditorDialog(QDialog):
    def __init__(
        self,
        action: ActionSpec | None = None,
        *,
        scenarios: list[Scenario] | None = None,
        commands: list[UserCommand] | None = None,
        app_names: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Действие")
        self.setMinimumWidth(580)
        self.setMinimumHeight(560)
        self.result_action: ActionSpec | None = None
        self._scenarios = scenarios or []
        self._commands = commands or []
        self._app_names = app_names or []
        self._fields: dict[str, QWidget] = {}
        self._loading = True
        self._current = action or ActionSpec(type=ActionType.RUN_APP, params=dict(DEFAULT_PARAMS[ActionType.RUN_APP]))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(QLabel("Тип действия"))
        self.type_combo = QComboBox()
        for action_type, label in ACTION_LABELS.items():
            self.type_combo.addItem(label, action_type)
        top.addWidget(self.type_combo, 1)
        layout.addLayout(top)
        self.hint = QLabel()
        self.hint.setObjectName("Small")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        label_form = QFormLayout()
        label_form.setSpacing(8)
        self.label_edit = QLineEdit(self._current.label or "")
        self.label_edit.setPlaceholderText("Необязательная подпись шага")
        label_form.addRow("Подпись", self.label_edit)
        layout.addLayout(label_form)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_host = QWidget()
        self.form_layout = QFormLayout(self.form_host)
        self.form_layout.setContentsMargins(0, 2, 4, 2)
        self.form_layout.setSpacing(9)
        self.scroll.setWidget(self.form_host)
        layout.addWidget(self.scroll, 1)

        self.json_group = QGroupBox("JSON-параметры (для сложных случаев)")
        json_layout = QVBoxLayout(self.json_group)
        self.json_check = QCheckBox("Использовать JSON вместо формы")
        json_layout.addWidget(self.json_check)
        self.json_edit = QPlainTextEdit()
        self.json_edit.setFont(_mono_font())
        self.json_edit.setFixedHeight(105)
        json_layout.addWidget(self.json_edit)
        layout.addWidget(self.json_group)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("role", "primary")
        layout.addWidget(buttons)

        index = self.type_combo.findData(self._current.type)
        self.type_combo.setCurrentIndex(max(0, index))
        self.type_combo.currentIndexChanged.connect(self._type_changed)
        self._type_changed()
        self._loading = False

    def _type_changed(self) -> None:
        action_type: ActionType = self.type_combo.currentData()
        self.hint.setText(ACTION_HINTS.get(action_type, ""))
        self._rebuild_form(action_type)
        params = dict(DEFAULT_PARAMS.get(action_type, {}))
        if action_type == self._current.type:
            params = dict(self._current.params)
        self.json_edit.setPlainText(json.dumps(params, ensure_ascii=False, indent=2))
        self.json_check.setChecked(False)

    def _clear_form(self) -> None:
        while self.form_layout.rowCount():
            self.form_layout.removeRow(0)
        self._fields.clear()

    def _field_line(self, key: str, value: Any = "", placeholder: str = "") -> QLineEdit:
        edit = QLineEdit(str(value if value is not None else ""))
        edit.setPlaceholderText(placeholder)
        self._fields[key] = edit
        return edit

    def _field_text(self, key: str, value: Any = "", height: int = 70) -> QPlainTextEdit:
        edit = QPlainTextEdit(str(value if value is not None else ""))
        edit.setFixedHeight(height)
        self._fields[key] = edit
        return edit

    def _browse_app(self, combo: QComboBox) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите приложение",
            "",
            "Программы (*.exe *.lnk);;Все файлы (*)",
        )
        if not path:
            return
        combo.setCurrentText(path)
        working = self._fields.get("working_dir")
        if isinstance(working, QLineEdit) and not working.text().strip():
            working.setText(str(Path(path).parent))

    def _field_check(self, key: str, value: bool = False) -> QCheckBox:
        check = QCheckBox()
        check.setChecked(bool(value))
        self._fields[key] = check
        return check

    def _rebuild_form(self, action_type: ActionType) -> None:
        params = self._current.params if action_type == self._current.type else DEFAULT_PARAMS.get(action_type, {})
        self._clear_form()
        if action_type == ActionType.RUN_APP:
            app_combo = QComboBox()
            app_combo.setEditable(True)
            app_combo.addItems(sorted(dict.fromkeys(self._app_names)))
            app_combo.setCurrentText(str(params.get("name", "")))
            self._fields["name"] = app_combo
            browse = QPushButton("Выбрать .exe…")
            browse.setProperty("role", "ghost")
            browse.setToolTip("Открыть проводник и выбрать программу, ярлык или .bat/.cmd")
            browse.clicked.connect(lambda: self._browse_app(app_combo))
            app_row = QHBoxLayout()
            app_row.setContentsMargins(0, 0, 0, 0)
            app_row.addWidget(app_combo, 1)
            app_row.addWidget(browse)
            app_widget = QWidget()
            app_widget.setLayout(app_row)
            self.form_layout.addRow("Приложение или путь", app_widget)
            self.form_layout.addRow("Аргументы (через пробел)", self._field_line("args", " ".join(params.get("args", []))))
            self.form_layout.addRow("Рабочая папка", self._field_line("working_dir", params.get("working_dir", "")))
        elif action_type == ActionType.OPEN_URL:
            self.form_layout.addRow("Ссылка", self._field_line("url", params.get("url", "https://")))
        elif action_type == ActionType.SYSTEM:
            op_combo = QComboBox()
            for operation, label in SYSTEM_OPERATIONS.items():
                op_combo.addItem(label, operation)
            idx = op_combo.findData(str(params.get("operation", "task_manager")))
            if idx >= 0:
                op_combo.setCurrentIndex(idx)
            self._fields["operation"] = op_combo
            self.form_layout.addRow("Операция", op_combo)
            self.form_layout.addRow("Папка (для Проводника)", self._field_line("path", params.get("path", "")))
            self.form_layout.addRow("Имя процесса/службы", self._field_line("name", params.get("name", "")))
            self.form_layout.addRow("URI настроек", self._field_line("uri", params.get("uri", "ms-settings:")))
            self.form_layout.addRow("Задержка, сек", self._field_spin("delay", int(params.get("delay", 0)), 0, 600))
            self.form_layout.addRow("Принудительно", self._field_check("force", bool(params.get("force", False))))
            mode = QComboBox()
            mode.addItem("Весь экран", "screen")
            mode.addItem("Активное окно", "window")
            mode_idx = mode.findData(params.get("mode", "screen"))
            mode.setCurrentIndex(max(0, mode_idx))
            self._fields["mode"] = mode
            self.form_layout.addRow("Скриншот", mode)
            self.form_layout.addRow("Скопировать в буфер", self._field_check("to_clipboard", bool(params.get("to_clipboard", True))))
            self.form_layout.addRow("Громкость 0–100", self._field_spin("value_pct", int(float(params.get("value", 0.5)) * 100), 0, 100))
            self.form_layout.addRow("Шаг громкости, %", self._field_spin("delta_pct", int(float(params.get("delta", 0.1)) * 100), -100, 100))
            self.form_layout.addRow("Без звука", self._field_check("muted", bool(params.get("muted", True))))
            self.form_layout.addRow("Лимит процессов", self._field_spin("limit", int(params.get("limit", 25)), 1, 100))
        elif action_type == ActionType.APP_ACTION:
            app_combo = QComboBox()
            app_combo.addItems(sorted(APP_ACTIONS))
            if params.get("app") in APP_ACTIONS:
                app_combo.setCurrentText(str(params.get("app")))
            self._fields["app"] = app_combo
            self.form_layout.addRow("Приложение", app_combo)
            action_combo = QComboBox()
            action_combo.setEditable(True)
            self._fields["action"] = action_combo
            self.form_layout.addRow("Действие", action_combo)
            app_combo.currentTextChanged.connect(lambda value: self._fill_app_actions(action_combo, value, str(params.get("action", ""))))
            self._fill_app_actions(action_combo, app_combo.currentText(), str(params.get("action", "")))
            self.form_layout.addRow("Steam AppID", self._field_line("app_id", params.get("app_id", "")))
            self.form_layout.addRow("Поиск / проект", self._field_line("query", params.get("query", params.get("path", ""))))
        elif action_type == ActionType.KEYS:
            keys = params.get("keys", [])
            text = "+".join(str(item) for item in keys) if isinstance(keys, list) else str(keys)
            self.form_layout.addRow("Клавиши", self._field_line("keys", text, "ctrl+alt+d"))
        elif action_type == ActionType.TYPE_TEXT:
            self.form_layout.addRow("Текст", self._field_text("text", params.get("text", ""), 90))
        elif action_type == ActionType.HTTP_REQUEST:
            method = QComboBox()
            method.addItems(["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"])
            method.setCurrentText(str(params.get("method", "GET")).upper())
            self._fields["method"] = method
            self.form_layout.addRow("Метод", method)
            self.form_layout.addRow("URL", self._field_line("url", params.get("url", "https://")))
            headers = params.get("headers", {})
            self.form_layout.addRow(
                "Headers (JSON)",
                self._field_text("headers", json.dumps(headers, ensure_ascii=False, indent=2) if headers else "{}", 70),
            )
            self.form_layout.addRow("Body", self._field_text("body", params.get("body", ""), 70))
            self.form_layout.addRow("JSON-путь результата", self._field_line("json_path", params.get("json_path", "")))
            self.form_layout.addRow("Таймаут, сек", self._field_double("timeout", float(params.get("timeout", 10.0)), 1.0, 30.0))
        elif action_type == ActionType.DELAY:
            self.form_layout.addRow("Задержка, мс", self._field_spin("ms", int(params.get("ms", 500)), 0, 300000))
        elif action_type == ActionType.CONDITION:
            self.form_layout.addRow("Выражение", self._field_line("expression", params.get("expression", "last.success")))
            note = QLabel(
                "Доступны last.success, last.data, contains(), startswith(), ==, !=, and/or.\n"
                "Ветки then/else задаются массивом действий в JSON ниже."
            )
            note.setObjectName("Small")
            note.setWordWrap(True)
            self.form_layout.addRow("", note)
        elif action_type == ActionType.NOTIFY:
            self.form_layout.addRow("Заголовок", self._field_line("title", params.get("title", "Dekstor")))
            self.form_layout.addRow("Сообщение", self._field_text("message", params.get("message", ""), 80))
        elif action_type == ActionType.SPEAK:
            self.form_layout.addRow("Текст", self._field_text("text", params.get("text", ""), 80))
        elif action_type == ActionType.RUN_SCENARIO:
            combo = QComboBox()
            for scenario in self._scenarios:
                combo.addItem(f"{scenario.name} (#{scenario.id})", scenario.id)
            current = params.get("scenario_id")
            if current:
                idx = combo.findData(int(current))
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            self._fields["scenario_id"] = combo
            self.form_layout.addRow("Сценарий", combo)
        elif action_type == ActionType.RUN_COMMAND:
            combo = QComboBox()
            combo.setEditable(True)
            combo.addItems([command.name for command in self._commands])
            combo.setCurrentText(str(params.get("name", "")))
            self._fields["name"] = combo
            self.form_layout.addRow("Команда", combo)

    def _field_spin(self, key: str, value: int, minimum: int, maximum: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(max(minimum, min(maximum, int(value))))
        self._fields[key] = spin
        return spin

    def _field_double(self, key: str, value: float, minimum: float, maximum: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(minimum, maximum)
        spin.setDecimals(1)
        spin.setValue(max(minimum, min(maximum, float(value))))
        self._fields[key] = spin
        return spin

    @staticmethod
    def _fill_app_actions(combo: QComboBox, app: str, selected: str) -> None:
        combo.blockSignals(True)
        combo.clear()
        actions = APP_ACTIONS.get(app, {})
        for key, label in actions.items():
            combo.addItem(label, key)
        index = combo.findData(selected)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)

    def _collect_params(self, action_type: ActionType) -> dict[str, Any]:
        def text(key: str) -> str:
            widget = self._fields.get(key)
            if isinstance(widget, QLineEdit):
                return widget.text().strip()
            if isinstance(widget, QPlainTextEdit):
                return widget.toPlainText()
            if isinstance(widget, QComboBox):
                return widget.currentText().strip()
            return ""

        params: dict[str, Any] = {}
        if action_type == ActionType.RUN_APP:
            combo = self._fields.get("name")
            params["name"] = combo.currentText().strip() if isinstance(combo, QComboBox) else text("name")
            args_text = text("args")
            if args_text:
                try:
                    params["args"] = shlex.split(args_text, posix=False)
                except ValueError:
                    params["args"] = args_text.split()
            working = text("working_dir")
            if working:
                params["working_dir"] = working
        elif action_type == ActionType.OPEN_URL:
            params["url"] = text("url")
        elif action_type == ActionType.SYSTEM:
            combo = self._fields.get("operation")
            operation = combo.currentData() if isinstance(combo, QComboBox) else "task_manager"
            params["operation"] = operation
            if operation == "explorer" and text("path"):
                params["path"] = text("path")
            if operation in {"kill_process", "service_start", "service_stop"}:
                params["name"] = text("name")
            if operation == "settings":
                params["uri"] = text("uri") or "ms-settings:"
            if operation in {"shutdown", "restart"}:
                spin = self._fields.get("delay")
                params["delay"] = spin.value() if isinstance(spin, QSpinBox) else 0
                check = self._fields.get("force")
                params["force"] = check.isChecked() if isinstance(check, QCheckBox) else False
            if operation == "screenshot":
                mode = self._fields.get("mode")
                params["mode"] = mode.currentData() if isinstance(mode, QComboBox) else "screen"
                check = self._fields.get("to_clipboard")
                params["to_clipboard"] = check.isChecked() if isinstance(check, QCheckBox) else True
            if operation in {"volume_set", "volume_step"}:
                value_spin = self._fields.get("value_pct")
                delta_spin = self._fields.get("delta_pct")
                if operation == "volume_set":
                    params["value"] = (value_spin.value() if isinstance(value_spin, QSpinBox) else 50) / 100
                else:
                    params["delta"] = (delta_spin.value() if isinstance(delta_spin, QSpinBox) else 10) / 100
            if operation == "mute":
                check = self._fields.get("muted")
                params["muted"] = check.isChecked() if isinstance(check, QCheckBox) else True
            if operation == "processes":
                spin = self._fields.get("limit")
                params["limit"] = spin.value() if isinstance(spin, QSpinBox) else 25
        elif action_type == ActionType.APP_ACTION:
            app_combo = self._fields.get("app")
            params["app"] = app_combo.currentText() if isinstance(app_combo, QComboBox) else "obs"
            action_combo = self._fields.get("action")
            if isinstance(action_combo, QComboBox):
                params["action"] = str(action_combo.currentData() or action_combo.currentText())
            else:
                params["action"] = text("action")
            for key in ("app_id", "query"):
                if text(key):
                    params[key] = text(key)
            if params["app"] == "vscode" and text("query"):
                params["path"] = text("query")
        elif action_type == ActionType.KEYS:
            keys_text = text("keys")
            params["keys"] = [part.strip() for part in keys_text.replace(" ", "").split("+") if part.strip()]
        elif action_type == ActionType.TYPE_TEXT:
            params["text"] = text("text")
        elif action_type == ActionType.HTTP_REQUEST:
            method = self._fields.get("method")
            params["method"] = method.currentText() if isinstance(method, QComboBox) else "GET"
            params["url"] = text("url")
            headers_text = text("headers").strip() or "{}"
            try:
                headers = json.loads(headers_text)
                if not isinstance(headers, dict):
                    raise ValueError
                if headers:
                    params["headers"] = headers
            except ValueError as exc:
                raise ValueError("Headers должны быть JSON-объектом") from exc
            body = text("body")
            if body:
                params["body"] = body
            if text("json_path"):
                params["json_path"] = text("json_path")
            timeout = self._fields.get("timeout")
            params["timeout"] = timeout.value() if isinstance(timeout, QDoubleSpinBox) else 10.0
        elif action_type == ActionType.DELAY:
            spin = self._fields.get("ms")
            params["ms"] = spin.value() if isinstance(spin, QSpinBox) else 0
        elif action_type == ActionType.CONDITION:
            params["expression"] = text("expression") or "last.success"
            params["then"] = []
            params["else"] = []
        elif action_type == ActionType.NOTIFY:
            params["title"] = text("title") or "Dekstor"
            params["message"] = text("message")
        elif action_type == ActionType.SPEAK:
            params["text"] = text("text")
        elif action_type == ActionType.RUN_SCENARIO:
            combo = self._fields.get("scenario_id")
            params["scenario_id"] = combo.currentData() if isinstance(combo, QComboBox) else 0
        elif action_type == ActionType.RUN_COMMAND:
            params["name"] = text("name")
        return params

    def _accept(self) -> None:
        action_type: ActionType = self.type_combo.currentData()
        label = self.label_edit.text().strip() or None
        try:
            if self.json_check.isChecked():
                payload = json.loads(self.json_edit.toPlainText())
                if not isinstance(payload, dict):
                    raise ValueError("JSON должен быть объектом параметров")
                action = ActionSpec(type=action_type, params=payload, label=label)
            else:
                action = ActionSpec(type=action_type, params=self._collect_params(action_type), label=label)
        except Exception as exc:
            QMessageBox.warning(self, "Проверьте действие", str(exc))
            return
        errors = validate_action(action)
        if errors:
            QMessageBox.warning(self, "Проверьте действие", "\n".join(errors))
            return
        self.result_action = action
        self.accept()


class ActionListEditor(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        header = QHBoxLayout()
        title = QLabel("Действия")
        title.setObjectName("Subtitle")
        header.addWidget(title)
        header.addStretch(1)
        self.add_button = primary_button("Добавить", "plus")
        self.add_button.clicked.connect(self.add_action)
        header.addWidget(self.add_button)
        layout.addLayout(header)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setMinimumHeight(180)
        self.list.itemDoubleClicked.connect(lambda _item: self.edit_current())
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.edit_button = QPushButton("Изменить")
        self.edit_button.setIcon(make_icon("edit", "#8194ad", 15))
        self.edit_button.clicked.connect(self.edit_current)
        self.remove_button = QPushButton("Удалить")
        self.remove_button.setIcon(make_icon("trash", "#ff6b7a", 15))
        self.remove_button.clicked.connect(self.remove_current)
        self.up_button = icon_button("chevron", "Выше", "#8194ad", 14)
        self.up_button.clicked.connect(lambda: self.move_current(-1))
        self.down_button = icon_button("chevron", "Ниже", "#8194ad", 14)
        self.down_button.setIcon(make_icon("chevron", "#8194ad", 14))
        self.down_button.clicked.connect(lambda: self.move_current(1))
        row.addWidget(self.edit_button)
        row.addWidget(self.remove_button)
        row.addStretch(1)
        row.addWidget(self.up_button)
        row.addWidget(self.down_button)
        layout.addLayout(row)

    def set_actions(self, actions: list[ActionSpec]) -> None:
        self.list.clear()
        for action in actions:
            self._append(action)

    def _append(self, action: ActionSpec) -> None:
        item = QListWidgetItem(
            f"{ACTION_LABELS.get(action.type, action.type.value)} — {action_summary(action)}"
        )
        item.setData(Qt.ItemDataRole.UserRole, action.model_dump(mode="json"))
        item.setToolTip(action_summary(action))
        self.list.addItem(item)

    def actions(self) -> list[ActionSpec]:
        result: list[ActionSpec] = []
        for index in range(self.list.count()):
            item = self.list.item(index)
            data = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(data, dict):
                try:
                    result.append(ActionSpec.model_validate(data))
                except Exception:
                    continue
        return result

    def add_action(self) -> None:
        window = self.window()
        scenarios = getattr(window, "available_scenarios", [])
        commands = getattr(window, "available_commands", [])
        app_names = getattr(window, "available_apps", [])
        dialog = ActionEditorDialog(
            scenarios=scenarios,
            commands=commands,
            app_names=app_names,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_action is not None:
            self._append(dialog.result_action)

    def edit_current(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole) or {}
        try:
            action = ActionSpec.model_validate(data)
        except Exception:
            action = None
        window = self.window()
        dialog = ActionEditorDialog(
            action,
            scenarios=getattr(window, "available_scenarios", []),
            commands=getattr(window, "available_commands", []),
            app_names=getattr(window, "available_apps", []),
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_action is not None:
            item.setData(Qt.ItemDataRole.UserRole, dialog.result_action.model_dump(mode="json"))
            item.setText(
                f"{ACTION_LABELS.get(dialog.result_action.type, dialog.result_action.type.value)} — "
                f"{action_summary(dialog.result_action)}"
            )

    def remove_current(self) -> None:
        item = self.list.currentItem()
        if item is not None:
            self.list.takeItem(self.list.row(item))

    def move_current(self, delta: int) -> None:
        row = self.list.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)


class CommandEditorDialog(QDialog):
    def __init__(
        self,
        command: UserCommand | None = None,
        *,
        scenarios: list[Scenario] | None = None,
        commands: list[UserCommand] | None = None,
        app_names: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Команда")
        self.resize(760, 720)
        self._existing = command
        self._json_dirty = False
        self._building = True
        self.command: UserCommand | None = None
        self.available_scenarios = scenarios or []
        self.available_commands = commands or []
        self.available_apps = app_names or []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        form_page = QWidget()
        form_layout = QVBoxLayout(form_page)
        form_layout.setContentsMargins(12, 12, 12, 12)
        form_layout.setSpacing(10)
        top_form = QFormLayout()
        self.name_edit = QLineEdit(command.name if command else "")
        self.name_edit.setPlaceholderText("например: Работа")
        top_form.addRow("Название", self.name_edit)
        self.enabled_check = QCheckBox("Команда включена")
        self.enabled_check.setChecked(command.enabled if command else True)
        top_form.addRow("", self.enabled_check)
        form_layout.addLayout(top_form)
        trigger_group = QGroupBox("Когда выполнять")
        trigger_layout = QVBoxLayout(trigger_group)
        self.trigger_editor = TriggerEditor()
        trigger_layout.addWidget(self.trigger_editor)
        form_layout.addWidget(trigger_group)
        self.actions_editor = ActionListEditor()
        self.actions_editor.set_actions(command.actions if command else [])
        form_layout.addWidget(self.actions_editor, 1)
        self.tabs.addTab(form_page, "Конструктор")
        self.json_edit = QPlainTextEdit()
        self.json_edit.setFont(_mono_font())
        self.tabs.addTab(self.json_edit, "JSON")
        if command:
            self.trigger_editor.set_trigger(command.trigger_spec)
            temporary = command.model_copy(deep=True)
            self._set_json(temporary.model_dump(mode="json"))
        else:
            self._set_json(
                {
                    "name": "",
                    "trigger_type": "phrase",
                    "trigger_value": "",
                    "actions": [],
                    "enabled": True,
                }
            )
        self.json_edit.textChanged.connect(self._mark_json_dirty)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("role", "primary")
        layout.addWidget(buttons)
        self._building = False

    def _set_json(self, payload: dict[str, Any]) -> None:
        self._building = True
        self.json_edit.setPlainText(json.dumps(payload, ensure_ascii=False, indent=2))
        self._building = False
        self._json_dirty = False

    def _mark_json_dirty(self) -> None:
        if not self._building:
            self._json_dirty = True

    def _accept(self) -> None:
        try:
            if self._json_dirty:
                payload = json.loads(self.json_edit.toPlainText())
                payload.pop("created_at", None)
                command = UserCommand.model_validate(payload)
                command.id = self._existing.id if self._existing else None
                command.created_at = self._existing.created_at if self._existing else datetime.now(timezone.utc)
            else:
                name = self.name_edit.text().strip()
                if not name:
                    raise ValueError("Укажите название команды")
                trigger_type = self.trigger_editor.trigger_type()
                trigger_value = self.trigger_editor.value()
                errors = self.trigger_editor.validate()
                if errors:
                    raise ValueError("\n".join(errors))
                command = UserCommand(
                    id=self._existing.id if self._existing else None,
                    name=name,
                    trigger_type=trigger_type,
                    trigger_value=trigger_value,
                    actions=self.actions_editor.actions(),
                    enabled=self.enabled_check.isChecked(),
                    created_at=self._existing.created_at if self._existing else datetime.now(timezone.utc),
                )
            if not command.name.strip():
                raise ValueError("Укажите название команды")
            errors = validate_actions(command.actions)
            if errors:
                raise ValueError("\n".join(errors))
        except Exception as exc:
            QMessageBox.warning(self, "Проверьте команду", str(exc))
            return
        self.command = command
        self.accept()


class ScenarioEditorDialog(QDialog):
    def __init__(
        self,
        scenario: Scenario | None = None,
        *,
        scenarios: list[Scenario] | None = None,
        commands: list[UserCommand] | None = None,
        app_names: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Сценарий")
        self.resize(780, 760)
        self._existing = scenario
        self._json_dirty = False
        self._building = True
        self.scenario: Scenario | None = None
        self.available_scenarios = scenarios or []
        self.available_commands = commands or []
        self.available_apps = app_names or []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        form_page = QWidget()
        form_layout = QVBoxLayout(form_page)
        form_layout.setContentsMargins(12, 12, 12, 12)
        form_layout.setSpacing(10)
        top_form = QFormLayout()
        self.name_edit = QLineEdit(scenario.name if scenario else "")
        self.name_edit.setPlaceholderText("например: Работа")
        top_form.addRow("Название", self.name_edit)
        self.description_edit = QLineEdit(scenario.description if scenario else "")
        self.description_edit.setPlaceholderText("Что делает сценарий")
        top_form.addRow("Описание", self.description_edit)
        self.enabled_check = QCheckBox("Сценарий включён")
        self.enabled_check.setChecked(scenario.enabled if scenario else True)
        top_form.addRow("", self.enabled_check)
        form_layout.addLayout(top_form)
        trigger_group = QGroupBox("Когда выполнять")
        trigger_layout = QVBoxLayout(trigger_group)
        self.trigger_editor = TriggerEditor()
        trigger_layout.addWidget(self.trigger_editor)
        form_layout.addWidget(trigger_group)
        self.actions_editor = ActionListEditor()
        self.actions_editor.set_actions(scenario.steps if scenario else [])
        form_layout.addWidget(self.actions_editor, 1)
        self.tabs.addTab(form_page, "Конструктор")
        self.json_edit = QPlainTextEdit()
        self.json_edit.setFont(_mono_font())
        self.tabs.addTab(self.json_edit, "JSON")
        if scenario:
            self.trigger_editor.set_trigger(scenario.trigger)
            temporary = scenario.model_copy(deep=True)
            self._set_json(temporary.model_dump(mode="json"))
        else:
            self._set_json(
                {
                    "name": "",
                    "description": "",
                    "trigger": {"type": "phrase", "value": ""},
                    "steps": [],
                    "enabled": True,
                }
            )
        self.json_edit.textChanged.connect(self._mark_json_dirty)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("role", "primary")
        layout.addWidget(buttons)
        self._building = False

    def _set_json(self, payload: dict[str, Any]) -> None:
        self._building = True
        self.json_edit.setPlainText(json.dumps(payload, ensure_ascii=False, indent=2))
        self._building = False
        self._json_dirty = False

    def _mark_json_dirty(self) -> None:
        if not self._building:
            self._json_dirty = True

    def _accept(self) -> None:
        try:
            if self._json_dirty:
                payload = json.loads(self.json_edit.toPlainText())
                payload.pop("created_at", None)
                scenario = Scenario.model_validate(payload)
                scenario.id = self._existing.id if self._existing else None
                scenario.created_at = self._existing.created_at if self._existing else datetime.now(timezone.utc)
            else:
                name = self.name_edit.text().strip()
                if not name:
                    raise ValueError("Укажите название сценария")
                errors = self.trigger_editor.validate()
                if errors:
                    raise ValueError("\n".join(errors))
                scenario = Scenario(
                    id=self._existing.id if self._existing else None,
                    name=name,
                    description=self.description_edit.text().strip(),
                    trigger=self.trigger_editor.trigger(),
                    steps=self.actions_editor.actions(),
                    enabled=self.enabled_check.isChecked(),
                    created_at=self._existing.created_at if self._existing else datetime.now(timezone.utc),
                )
            if not scenario.name.strip():
                raise ValueError("Укажите название сценария")
            errors = validate_actions(scenario.steps)
            if errors:
                raise ValueError("\n".join(errors))
        except Exception as exc:
            QMessageBox.warning(self, "Проверьте сценарий", str(exc))
            return
        self.scenario = scenario
        self.accept()
