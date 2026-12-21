"""Application bootstrap: services, single instance, Qt event loop."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from types import SimpleNamespace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .constants import APP_NAME, ensure_runtime_dirs
from .core.actions import ActionExecutor
from .core.async_runtime import AsyncRuntime
from .core.builtin import BuiltinService
from .core.command_service import CommandService
from .core.event_bus import EventBus
from .core.logging_setup import setup_logging
from .core.router import CommandRouter
from .core.scenario_service import ScenarioService
from .core.single_instance import SingleInstance
from .i18n import set_language
from .integrations.ai_chat import AIChatService, DeepSeekClient, OllamaClient
from .integrations.connectors import ConnectorService
from .integrations.apps.manager import AppManager
from .integrations.hotkeys import GlobalHotkeyManager
from .integrations.sites.service import SiteService
from .integrations.system.windows import WindowsSystemService
from .scenarios.scheduler import ScenarioScheduler
from .settings.autostart import AutostartManager
from .settings.config import ConfigStore
from .settings.secrets import SecretStore
from .storage.db import DataStore
from .ui.controller import AppController
from .ui.main_window import MainWindow
from .ui.theme import apply_theme
from .ui.agent_overlay import install_overlay_dispatcher
from .ui.tray import TrayIcon
from .voice.player import AudioPlayer
from .voice.stt import STTService
from .voice.tts import TTSService

log = logging.getLogger(__name__)


def _set_app_user_model_id() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Dekstor.V2.Desktop")
        except Exception:
            pass


def create_application(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    ensure_runtime_dirs()
    _set_app_user_model_id()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Dekstor")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")

    mutex = SingleInstance()
    if not mutex.acquire():
        QMessageBox.information(
            None,
            APP_NAME,
            f"{APP_NAME} уже запущен.\n\nНайдите иконку в системном трее или завершите текущий экземпляр.",
        )
        return 0

    controller = None
    try:
        config_store = ConfigStore()
        config = config_store.load()
        from .settings.setup_defaults import apply_setup_defaults

        if apply_setup_defaults(config_store):
            config = config_store.config
        set_language(config.general.language)
        setup_logging(config.advanced.log_level)
        log.info("Starting %s %s on Python %s", APP_NAME, __version__, sys.version.split()[0])
        if "--minimized" in argv:
            config.general.start_minimized = True
        store = DataStore()
        bus = EventBus()
        secrets = SecretStore()
        autostart = AutostartManager()
        runtime = AsyncRuntime()
        runtime.start()
        system = WindowsSystemService()
        apps = AppManager(store.apps, lambda: config_store.config)
        sites = SiteService(store.sites, apps)
        tts = TTSService(lambda: config_store.config, bus)
        player = AudioPlayer()
        stt = STTService(lambda: config_store.config)
        ai_client = DeepSeekClient(secrets, lambda: config_store.config)
        ollama_client = OllamaClient(lambda: config_store.config)
        ai = AIChatService(
            ai_client, store.chat, lambda: config_store.config, bus, ollama=ollama_client
        )
        connectors = ConnectorService(lambda: config_store.config, secrets)
        executor = ActionExecutor(lambda: config_store.config)
        commands = CommandService(store, executor, lambda: config_store.config, bus)
        scenarios = ScenarioService(store, executor, lambda: config_store.config, bus)
        commands.scenario_service = scenarios
        scenarios.command_service = commands
        builtin = BuiltinService(system, apps, sites, tts, bus, lambda: config_store.config)
        router = CommandRouter(
            store,
            builtin,
            commands,
            scenarios,
            lambda: config_store.config,
            bus,
        )
        scheduler = ScenarioScheduler(
            router,
            scenarios,
            lambda: config_store.config,
            runtime,
            bus,
            command_service=commands,
        )
        hotkeys = GlobalHotkeyManager()
        window = MainWindow(config, store, commands, scenarios)
        tray = TrayIcon()
        ctx = SimpleNamespace(
            config_store=config_store,
            store=store,
            bus=bus,
            secrets=secrets,
            autostart=autostart,
            runtime=runtime,
            system=system,
            apps=apps,
            sites=sites,
            tts=tts,
            player=player,
            stt=stt,
            ai_client=ai_client,
            ai=ai,
            connectors=connectors,
            executor=executor,
            commands=commands,
            scenarios=scenarios,
            builtin=builtin,
            router=router,
            scheduler=scheduler,
            hotkeys=hotkeys,
        )
        apply_theme(app, config.general.theme, config.general.accent_color)
        install_overlay_dispatcher()
        controller = AppController(app, window, tray, ctx)
        app.aboutToQuit.connect(controller.on_about_to_quit)
        app.commitDataRequest.connect(controller.on_session_end)
        controller.start()
        if "--smoke-test" in argv:
            def _finish_smoke() -> None:
                log.info("Smoke test finishing")
                app.quit()

            smoke_timer = QTimer(app)
            smoke_timer.setSingleShot(True)
            smoke_timer.timeout.connect(_finish_smoke)
            smoke_timer.start(1800)
        log.debug("Entering Qt event loop")
        exit_code = app.exec()
        log.debug("Qt event loop exited: %s", exit_code)
        return int(exit_code)
    except Exception as exc:
        log.exception("Fatal startup error")
        if "--smoke-test" not in argv:
            QMessageBox.critical(None, f"{APP_NAME} — ошибка запуска", str(exc))
        return 1
    finally:
        try:
            if controller is not None:
                controller.on_about_to_quit()
        except Exception:
            pass
        mutex.release()


def main(argv: list[str] | None = None) -> int:
    return create_application(argv)


if __name__ == "__main__":
    raise SystemExit(main())
