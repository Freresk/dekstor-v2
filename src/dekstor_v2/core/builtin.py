"""Execution of built-in local intents (system, apps, sites, utility)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Callable

from ..nlp.parser import BuiltinIntent
from .models import ExecutionResult

log = logging.getLogger(__name__)

HELP_TEXT = """Я умею без интернета и ИИ:

• «Открой ютуб», «открой телеграм», «запусти steam»
• «Найди в ютубе котиков», «загугли погоду», «найди на github python»
• «Выключи компьютер», «перезагрузи ПК», «заблокируй экран»
• «Сделай скриншот», «очисти корзину», «открой диспетчер задач»
• «Громче», «тише», «выключи звук», «громкость 40»
• «Который час», «покажи процессы»
• «Открой папку Загрузки», «открой настройки»
• «Запусти игру 730», «включи запись OBS»
• «Стоп» — остановить озвучку

Всё остальное я передаю DeepSeek. Пользовательские фразы и сценарии
создаются в разделах «Команды» и «Сценарии»."""


class BuiltinService:
    def __init__(
        self,
        system,
        apps,
        sites,
        tts,
        event_bus=None,
        config_provider: Callable[[], Any] | None = None,
    ) -> None:
        self.system = system
        self.apps = apps
        self.sites = sites
        self.tts = tts
        self.event_bus = event_bus
        self.config_provider = config_provider

    async def execute(self, intent: BuiltinIntent) -> ExecutionResult:
        try:
            name = intent.name
            args = dict(intent.args)
            if name == "system":
                operation = str(args.pop("operation", ""))
                message, data = await asyncio.to_thread(self.system.run, operation, **args)
                return ExecutionResult.ok(message, **data)
            if name == "run_app":
                message, data = await asyncio.to_thread(self.apps.launch, str(args.get("name", "")))
                return ExecutionResult.ok(message, **data)
            if name == "app_action":
                app = str(args.pop("app", ""))
                action = str(args.pop("action", ""))
                message, data = await asyncio.to_thread(self.apps.action, app, action, **args)
                return ExecutionResult.ok(message, **data)
            if name == "file_search":
                from ..integrations.system.file_search import FileSearchService

                message, data = await asyncio.to_thread(
                    FileSearchService().run,
                    str(args.get("mode", "name")),
                    str(args.get("query", "")),
                )
                return ExecutionResult.ok(message, **data)
            if name == "automation":
                from ..integrations.system.automation import UIAutomationService

                action = str(args.pop("action", "active"))
                message, data = await asyncio.to_thread(
                    UIAutomationService().run, action, args
                )
                return ExecutionResult.ok(message, **data)
            if name == "site":
                message, data = await asyncio.to_thread(self.sites.open_site, str(args.get("name", "")))
                return ExecutionResult.ok(message, **data)
            if name == "url":
                message, data = await asyncio.to_thread(self.sites.open_url, str(args.get("url", "")))
                return ExecutionResult.ok(message, **data)
            if name == "search":
                message, data = await asyncio.to_thread(
                    self.sites.search,
                    str(args.get("site", "Google")),
                    str(args.get("query", "")),
                )
                return ExecutionResult.ok(message, **data)
            if name == "time":
                now = datetime.now()
                weekdays = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
                months = [
                    "января",
                    "февраля",
                    "марта",
                    "апреля",
                    "мая",
                    "июня",
                    "июля",
                    "августа",
                    "сентября",
                    "октября",
                    "ноября",
                    "декабря",
                ]
                response = (
                    f"Сейчас {now.strftime('%H:%M')}, {weekdays[now.weekday()]}, "
                    f"{now.day} {months[now.month - 1]} {now.year} года."
                )
                return ExecutionResult.ok(response)
            if name == "help":
                return ExecutionResult.ok(HELP_TEXT)
            if name == "stop_tts":
                if self.tts is not None:
                    self.tts.stop()
                return ExecutionResult.ok("Озвучка остановлена.")
            if name == "app_settings":
                if self.event_bus is not None:
                    self.event_bus.open_settings_requested.emit()
                return ExecutionResult.ok("Открываю настройки.")
            return ExecutionResult.fail(f"Встроенная команда «{name}» не реализована")
        except Exception as exc:
            log.exception("Builtin command failed: %s", intent.name)
            return ExecutionResult.fail(str(exc) or f"Ошибка команды «{intent.name}»")
