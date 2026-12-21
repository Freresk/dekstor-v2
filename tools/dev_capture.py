"""Developer-only screenshot helper. Not imported by the application."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("DEKSTOR_DATA_DIR", str(ROOT / ".capture-data"))
os.environ.setdefault("DEKSTOR_LOG_DIR", str(ROOT / ".capture-data" / "logs"))
os.environ.setdefault("DEKSTOR_CACHE_DIR", str(ROOT / ".capture-data" / "cache"))
os.environ.setdefault("DEKSTOR_PICTURES_DIR", str(ROOT / ".capture-data" / "pics"))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dekstor_v2.core.actions import ActionExecutor  # noqa: E402
from dekstor_v2.core.command_service import CommandService  # noqa: E402
from dekstor_v2.core.scenario_service import ScenarioService  # noqa: E402
from dekstor_v2.integrations.apps.manager import AppManager  # noqa: E402
from dekstor_v2.settings.autostart import AutostartManager  # noqa: E402
from dekstor_v2.settings.config import ConfigStore  # noqa: E402
from dekstor_v2.storage.db import DataStore  # noqa: E402
from dekstor_v2.ui.main_window import MainWindow  # noqa: E402
from dekstor_v2.ui.settings_dialog import SettingsDialog  # noqa: E402
from dekstor_v2.ui.theme import apply_theme  # noqa: E402


class FakeSTT:
    def status(self):
        return type("Status", (), {"available": False, "model_path": "", "message": "Модель Vosk не найдена"})()

    def input_devices(self):
        return [{"index": 0, "name": "Микрофон (Realtek)", "channels": 1, "hostapi": 0}]

    def open_model_page(self):
        pass


class FakeTTS:
    def voices(self, engine=None):
        return ["Системный голос Windows", "Microsoft Irina"]

    def speak(self, text, voice=None):
        pass


def capture(name: str, widget, wait: int = 900) -> None:
    app = QApplication.instance()
    widget.show()
    app.processEvents()
    QTimer.singleShot(wait, lambda: (widget.grab().save(str(ROOT / "artifacts" / name)), app.quit()))
    app.exec()


def capture_settings(widget, name: str) -> None:
    app = QApplication.instance()
    widget.show()
    widget.nav.setCurrentRow(5)
    app.processEvents()
    QTimer.singleShot(900, lambda: (widget.grab().save(str(ROOT / "artifacts" / name)), app.quit()))
    app.exec()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", action="store_true")
    parser.add_argument("--empty", action="store_true")
    args = parser.parse_args()
    app = QApplication([])
    app.setStyle("Fusion")
    config_store = ConfigStore()
    config = config_store.load()
    store = DataStore()
    executor = ActionExecutor(lambda: config)
    commands = CommandService(store, executor, lambda: config)
    scenarios = ScenarioService(store, executor, lambda: config)
    commands.scenario_service = scenarios
    scenarios.command_service = commands
    apply_theme(app, config.general.theme, config.general.accent_color)
    if args.settings:
        settings = SettingsDialog(
            config,
            None,
            FakeSTT(),
            FakeTTS(),
            AppManager(store.apps, lambda: config),
            config_store,
            AutostartManager(),
            None,
            store=store,
        )
        capture_settings(settings, "settings-integrations.png")
    else:
        window = MainWindow(config, store, commands, scenarios)
        if args.empty:
            capture("main-window-empty.png", window)
        else:
            window.add_message("user", "Как открыть YouTube голосом?")
            window.begin_stream("deepseek-chat")
            window.append_delta("Скажите **«Открой YouTube»** командному микрофону — сработает локальная команда без ИИ.\n\n")
            window.append_delta("Для вопроса ИИ используйте микрофон в поле чата или `Ctrl+Alt+D`.")
            window.finish_stream()
            window.add_feed("Встроенная команда: site — Открываю YouTube.", True)
            capture("main-window-chat.png", window)
    store.close()


if __name__ == "__main__":
    main()
