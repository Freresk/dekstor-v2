"""Commands and scenarios management pages."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.models import Scenario, TriggerType, UserCommand, parse_actions_payload
from .automation_editors import CommandEditorDialog, ScenarioEditorDialog
from .icons import make_icon
from .widgets import ghost_button, icon_button, primary_button


def _trigger_text_command(command: UserCommand) -> str:
    mapping = {
        TriggerType.PHRASE: f"Фраза: «{command.trigger_value}»",
        TriggerType.HOTKEY: f"Клавиши: {command.trigger_value}",
        TriggerType.SCHEDULE: f"Cron: {command.trigger_value}",
        TriggerType.APP_START: "При запуске Dekstor",
        TriggerType.EVENT: f"Событие: {command.trigger_value}",
        TriggerType.MANUAL: "Вручную",
    }
    return mapping.get(command.trigger_type, command.trigger_value)


def _trigger_text_scenario(scenario: Scenario) -> str:
    trigger = scenario.trigger
    mapping = {
        TriggerType.PHRASE: f"Фраза: «{trigger.value}»",
        TriggerType.HOTKEY: f"Клавиши: {trigger.hotkey or trigger.value}",
        TriggerType.SCHEDULE: f"Cron: {trigger.cron or trigger.value}",
        TriggerType.APP_START: "При запуске Dekstor",
        TriggerType.EVENT: f"Событие: {trigger.event or trigger.value}",
        TriggerType.MANUAL: "Вручную",
    }
    return mapping.get(trigger.type, trigger.value)


def _page_header(title: str, subtitle: str) -> tuple[QVBoxLayout, QHBoxLayout]:
    layout = QVBoxLayout()
    layout.setContentsMargins(24, 18, 24, 18)
    layout.setSpacing(11)
    header = QHBoxLayout()
    text = QVBoxLayout()
    text.setSpacing(1)
    title_label = QLabel(title)
    title_label.setObjectName("Title")
    subtitle_label = QLabel(subtitle)
    subtitle_label.setObjectName("Muted")
    subtitle_label.setWordWrap(True)
    text.addWidget(title_label)
    text.addWidget(subtitle_label)
    header.addLayout(text)
    header.addStretch(1)
    layout.addLayout(header)
    return layout, header


class CommandsPage(QWidget):
    changed = Signal()
    run_requested = Signal(str)

    def __init__(self, store, command_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Page")
        self.store = store
        self.commands = command_service
        self.available_scenarios = store.scenarios.list()
        self.available_commands = store.commands.list()
        self.available_apps: list[str] = []
        layout, header = _page_header(
            "Команды",
            "Автономные фразы без ИИ: приложение, сайт, клавиши, HTTP или цепочка действий.",
        )
        self.add_button = primary_button("Новая команда", "plus")
        self.add_button.clicked.connect(self.add_command)
        header.addWidget(self.add_button)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.edit_button = ghost_button("Изменить", "edit")
        self.edit_button.clicked.connect(self.edit_command)
        self.delete_button = ghost_button("Удалить", "trash")
        self.delete_button.clicked.connect(self.delete_command)
        self.run_button = ghost_button("Выполнить", "play")
        self.run_button.clicked.connect(self.run_command)
        toolbar.addWidget(self.edit_button)
        toolbar.addWidget(self.delete_button)
        toolbar.addWidget(self.run_button)
        toolbar.addStretch(1)
        self.import_button = ghost_button("Импорт JSON", "upload")
        self.import_button.clicked.connect(self.import_json)
        self.export_button = ghost_button("Экспорт JSON", "download")
        self.export_button.clicked.connect(self.export_json)
        toolbar.addWidget(self.import_button)
        toolbar.addWidget(self.export_button)
        layout.addLayout(toolbar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "Название", "Триггер", "Действия", "Статус"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 38)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemDoubleClicked.connect(lambda _item: self.edit_command())
        self.table.itemChanged.connect(self._item_changed)
        self.all_table = QTableWidget(0, 3)
        self.all_table.setHorizontalHeaderLabels(["Источник", "Команда", "Что делает"])
        self.all_table.setAlternatingRowColors(True)
        self.all_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.all_table.verticalHeader().setVisible(False)
        self.all_table.verticalHeader().setDefaultSectionSize(38)
        all_header = self.all_table.horizontalHeader()
        all_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        all_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        all_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.all_table.itemDoubleClicked.connect(lambda _item: self.edit_command())
        self.tabs = QTabWidget()
        self.tabs.addTab(self.table, "Мои команды")
        self.tabs.addTab(self.all_table, "Все команды")
        layout.addWidget(self.tabs, 1)
        self._refreshing = False
        self.refresh()
        self.setLayout(layout)

    def _refresh_all_commands(self, commands) -> None:
        rows: list[tuple[str, str, str, int | None]] = [
            ("Встроенная", "Открой <приложение>", "Запуск программы или открытие сайта", None),
            ("Встроенная", "Найди в <сайте> <запрос>", "Поиск в YouTube, Google, GitHub и других", None),
            ("Встроенная", "Загугли <запрос>", "Поиск в Google", None),
            ("Встроенная", "Сделай скриншот", "Снимок экрана или активного окна", None),
            ("Встроенная", "Который час", "Текущее время и дата", None),
            ("Встроенная", "Громче / тише / выключи звук", "Управление громкостью Windows", None),
            ("Встроенная", "Выключи компьютер / перезагрузи ПК", "Питание Windows с подтверждением", None),
            ("Встроенная", "Заблокируй экран", "Блокировка рабочей станции", None),
            ("Встроенная", "Очисти корзину", "Очистка корзины с подтверждением", None),
            ("Встроенная", "Открой диспетчер задач", "Диспетчер задач Windows", None),
            ("Встроенная", "Открой папку Загрузки", "Проводник с нужной папкой", None),
            ("Встроенная", "Запусти игру 730", "Запуск игры Steam по AppID", None),
            ("Встроенная", "Следующий трек / пауза", "Управление медиаплеером", None),
            ("Встроенная", "Открой Steam / CS2 / Project Zomboid", "Запуск приложений и игр", None),
            ("Встроенная", "Стоп", "Остановить озвучку", None),
            ("Встроенная", "Помощь", "Список возможностей", None),
        ]
        for command in commands:
            rows.append(
                (
                    "Моя команда",
                    command.name,
                    f"{_trigger_text_command(command)} · "
                    + (" → ".join(action.type.value for action in command.actions) or "нет действий"),
                    command.id,
                )
            )
        self.all_table.setRowCount(len(rows))
        for row, (source, name, description, command_id) in enumerate(rows):
            source_item = QTableWidgetItem(source)
            source_item.setForeground(QColor("#8194ad"))
            self.all_table.setItem(row, 0, source_item)
            name_item = QTableWidgetItem(name)
            if command_id is not None:
                name_item.setData(Qt.ItemDataRole.UserRole, command_id)
            self.all_table.setItem(row, 1, name_item)
            self.all_table.setItem(row, 2, QTableWidgetItem(description))

    def refresh(self) -> None:
        self._refreshing = True
        commands = self.store.commands.list()
        self.available_commands = commands
        self.table.clearSpans()
        self.table.setRowCount(len(commands))
        if not commands:
            self.table.setRowCount(1)
            empty = QTableWidgetItem("Пока нет команд. Нажмите «Новая команда», чтобы создать первую.")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            empty.setForeground(QColor("#8194ad"))
            empty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(0, 0, empty)
            self.table.setSpan(0, 0, 1, 5)
            self._refresh_all_commands(commands)
            self._refreshing = False
            return
        for row, command in enumerate(commands):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            check.setCheckState(Qt.CheckState.Checked if command.enabled else Qt.CheckState.Unchecked)
            check.setData(Qt.ItemDataRole.UserRole, command.id)
            self.table.setItem(row, 0, check)
            name = QTableWidgetItem(command.name)
            name.setData(Qt.ItemDataRole.UserRole, command.id)
            self.table.setItem(row, 1, name)
            self.table.setItem(row, 2, QTableWidgetItem(_trigger_text_command(command)))
            actions = " → ".join(action.type.value for action in command.actions) or "—"
            self.table.setItem(row, 3, QTableWidgetItem(actions))
            status = QTableWidgetItem("Включена" if command.enabled else "Выключена")
            status.setForeground(Qt.GlobalColor.green if command.enabled else Qt.GlobalColor.gray)
            self.table.setItem(row, 4, status)
        self._refresh_all_commands(commands)
        self._refreshing = False
        if not commands:
            self.table.setRowCount(0)

    def _selected(self) -> UserCommand | None:
        table = self.all_table if self.tabs.currentWidget() is self.all_table else self.table
        row = table.currentRow()
        if row < 0:
            return None
        item = table.item(row, 1)
        if item is None:
            return None
        command_id = item.data(Qt.ItemDataRole.UserRole)
        if command_id is None:
            return None
        return self.store.commands.get(int(command_id))

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._refreshing or item.column() != 0:
            return
        command_id = item.data(Qt.ItemDataRole.UserRole)
        if command_id is None:
            return
        enabled = item.checkState() == Qt.CheckState.Checked
        self.store.commands.set_enabled(int(command_id), enabled)
        self.changed.emit()
        self.refresh()

    def add_command(self) -> None:
        dialog = CommandEditorDialog(
            scenarios=self.store.scenarios.list(),
            commands=self.store.commands.list(),
            app_names=self.available_apps,
            parent=self,
        )
        if dialog.exec() == CommandEditorDialog.DialogCode.Accepted and dialog.command is not None:
            try:
                self.commands.register(dialog.command)
            except Exception as exc:
                QMessageBox.warning(self, "Не удалось сохранить", str(exc))
                return
            self.refresh()
            self.changed.emit()

    def edit_command(self) -> None:
        command = self._selected()
        if command is None:
            QMessageBox.information(self, "Команды", "Выберите команду в таблице.")
            return
        dialog = CommandEditorDialog(
            command,
            scenarios=self.store.scenarios.list(),
            commands=self.store.commands.list(),
            app_names=self.available_apps,
            parent=self,
        )
        if dialog.exec() == CommandEditorDialog.DialogCode.Accepted and dialog.command is not None:
            try:
                self.commands.register(dialog.command)
            except Exception as exc:
                QMessageBox.warning(self, "Не удалось сохранить", str(exc))
                return
            self.refresh()
            self.changed.emit()

    def delete_command(self) -> None:
        command = self._selected()
        if command is None or command.id is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить команду",
            f"Удалить команду «{command.name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.commands.delete(command.id)
            self.refresh()
            self.changed.emit()

    def run_command(self) -> None:
        command = self._selected()
        if command is None:
            return
        self.run_requested.emit(command.name)

    def export_json(self) -> None:
        commands = self.store.commands.list()
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт команд", "dekstor-commands.json", "JSON (*.json)")
        if not path:
            return
        payload = [command.model_dump(mode="json") for command in commands]
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(self, "Экспорт", f"Сохранено команд: {len(payload)}")

    def import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт команд", "", "JSON (*.json)")
        if not path:
            return
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("Ожидался массив команд")
            imported = 0
            for item in raw:
                item.pop("id", None)
                item.pop("created_at", None)
                command = UserCommand.model_validate(item)
                self.commands.register(command)
                imported += 1
        except Exception as exc:
            QMessageBox.warning(self, "Импорт", f"Не удалось импортировать: {exc}")
            return
        self.refresh()
        self.changed.emit()
        QMessageBox.information(self, "Импорт", f"Импортировано команд: {imported}")


class ScenariosPage(QWidget):
    changed = Signal()
    run_requested = Signal(int)

    def __init__(self, store, scenario_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Page")
        self.store = store
        self.scenarios = scenario_service
        self.available_apps: list[str] = []
        layout, header = _page_header(
            "Сценарии",
            "Последовательности действий с ветвлениями и задержками. Готовые шаблоны можно включить.",
        )
        self.add_button = primary_button("Новый сценарий", "plus")
        self.add_button.clicked.connect(self.add_scenario)
        header.addWidget(self.add_button)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.edit_button = ghost_button("Изменить", "edit")
        self.edit_button.clicked.connect(self.edit_scenario)
        self.delete_button = ghost_button("Удалить", "trash")
        self.delete_button.clicked.connect(self.delete_scenario)
        self.run_button = ghost_button("Выполнить", "play")
        self.run_button.clicked.connect(self.run_scenario)
        toolbar.addWidget(self.edit_button)
        toolbar.addWidget(self.delete_button)
        toolbar.addWidget(self.run_button)
        toolbar.addStretch(1)
        self.import_button = ghost_button("Импорт JSON", "upload")
        self.import_button.clicked.connect(self.import_json)
        self.export_button = ghost_button("Экспорт JSON", "download")
        self.export_button.clicked.connect(self.export_json)
        toolbar.addWidget(self.import_button)
        toolbar.addWidget(self.export_button)
        layout.addLayout(toolbar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "Название", "Триггер", "Шаги", "Статус"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 38)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemDoubleClicked.connect(lambda _item: self.edit_scenario())
        self.table.itemChanged.connect(self._item_changed)
        layout.addWidget(self.table, 1)
        self._refreshing = False
        self.refresh()
        self.setLayout(layout)

    def refresh(self) -> None:
        self._refreshing = True
        scenarios = self.store.scenarios.list()
        self.table.clearSpans()
        self.table.setRowCount(len(scenarios))
        if not scenarios:
            self.table.setRowCount(1)
            empty = QTableWidgetItem("Пока нет сценариев. Создайте первый или импортируйте JSON.")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            empty.setForeground(QColor("#8194ad"))
            empty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(0, 0, empty)
            self.table.setSpan(0, 0, 1, 5)
            self._refreshing = False
            return
        for row, scenario in enumerate(scenarios):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            check.setCheckState(Qt.CheckState.Checked if scenario.enabled else Qt.CheckState.Unchecked)
            check.setData(Qt.ItemDataRole.UserRole, scenario.id)
            self.table.setItem(row, 0, check)
            name = QTableWidgetItem(scenario.name)
            name.setData(Qt.ItemDataRole.UserRole, scenario.id)
            name.setToolTip(scenario.description)
            self.table.setItem(row, 1, name)
            self.table.setItem(row, 2, QTableWidgetItem(_trigger_text_scenario(scenario)))
            steps = " → ".join(action.type.value for action in scenario.steps) or "—"
            self.table.setItem(row, 3, QTableWidgetItem(steps))
            status = QTableWidgetItem("Включён" if scenario.enabled else "Выключен")
            self.table.setItem(row, 4, status)
        self._refreshing = False

    def _selected(self) -> Scenario | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 1)
        if item is None:
            return None
        scenario_id = item.data(Qt.ItemDataRole.UserRole)
        if scenario_id is None:
            return None
        return self.store.scenarios.get(int(scenario_id))

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._refreshing or item.column() != 0:
            return
        scenario_id = item.data(Qt.ItemDataRole.UserRole)
        if scenario_id is None:
            return
        self.store.scenarios.set_enabled(int(scenario_id), item.checkState() == Qt.CheckState.Checked)
        self.refresh()
        self.changed.emit()

    def add_scenario(self) -> None:
        dialog = ScenarioEditorDialog(
            scenarios=self.store.scenarios.list(),
            commands=self.store.commands.list(),
            app_names=self.available_apps,
            parent=self,
        )
        if dialog.exec() == ScenarioEditorDialog.DialogCode.Accepted and dialog.scenario is not None:
            try:
                self.scenarios.register(dialog.scenario)
            except Exception as exc:
                QMessageBox.warning(self, "Не удалось сохранить", str(exc))
                return
            self.refresh()
            self.changed.emit()

    def edit_scenario(self) -> None:
        scenario = self._selected()
        if scenario is None:
            QMessageBox.information(self, "Сценарии", "Выберите сценарий в таблице.")
            return
        dialog = ScenarioEditorDialog(
            scenario,
            scenarios=self.store.scenarios.list(),
            commands=self.store.commands.list(),
            app_names=self.available_apps,
            parent=self,
        )
        if dialog.exec() == ScenarioEditorDialog.DialogCode.Accepted and dialog.scenario is not None:
            try:
                self.scenarios.register(dialog.scenario)
            except Exception as exc:
                QMessageBox.warning(self, "Не удалось сохранить", str(exc))
                return
            self.refresh()
            self.changed.emit()

    def delete_scenario(self) -> None:
        scenario = self._selected()
        if scenario is None or scenario.id is None:
            return
        answer = QMessageBox.question(
            self,
            "Удалить сценарий",
            f"Удалить сценарий «{scenario.name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.scenarios.delete(scenario.id)
            self.refresh()
            self.changed.emit()

    def run_scenario(self) -> None:
        scenario = self._selected()
        if scenario is not None and scenario.id is not None:
            self.run_requested.emit(scenario.id)

    def export_json(self) -> None:
        scenario = self._selected()
        scenarios = [scenario] if scenario else self.store.scenarios.list()
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт сценариев", "dekstor-scenarios.json", "JSON (*.json)")
        if not path:
            return
        payload = [item.model_dump(mode="json") for item in scenarios if item is not None]
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(self, "Экспорт", f"Сохранено сценариев: {len(payload)}")

    def import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт сценариев", "", "JSON (*.json)")
        if not path:
            return
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raw = [raw]
            imported = 0
            for item in raw:
                item.pop("id", None)
                item.pop("created_at", None)
                scenario = Scenario.model_validate(item)
                self.scenarios.register(scenario)
                imported += 1
        except Exception as exc:
            QMessageBox.warning(self, "Импорт", f"Не удалось импортировать: {exc}")
            return
        self.refresh()
        self.changed.emit()
        QMessageBox.information(self, "Импорт", f"Импортировано сценариев: {imported}")
