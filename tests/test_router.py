from __future__ import annotations

import asyncio
from types import SimpleNamespace

from dekstor_v2.core.actions import ActionContext, ActionExecutor
from dekstor_v2.core.builtin import BuiltinService
from dekstor_v2.core.command_service import CommandService
from dekstor_v2.core.models import ActionSpec, ActionType, ExecutionResult, RouteKind, Scenario, TriggerSpec, TriggerType, UserCommand
from dekstor_v2.core.router import CommandRouter
from dekstor_v2.core.scenario_service import ScenarioService
from dekstor_v2.storage.db import Database, DataStore


class FakeSystem:
    def run(self, operation, **params):
        return f"ok:{operation}", {"operation": operation}


class FakeApps:
    def launch(self, name, args=None, working_dir=""):
        return "launched", {}

    def action(self, app, action, **params):
        return "action", {}

    def all_aliases(self):
        return ["steam", "стим", "vscode", "яндекс музыка", "музыка"]


class FakeSites:
    def open_site(self, name):
        return f"site:{name}", {"site": name}

    def open_url(self, url):
        return "opened", {"url": url}

    def search(self, site, query):
        return "search", {"site": site}

    def aliases(self):
        return ["youtube", "ютуб", "google", "гугл", "github", "гитхаб"]


class FakeTTS:
    def stop(self):
        pass

    async def speak_async(self, text, voice=None):
        pass


class Config:
    general = SimpleNamespace(confirm_dangerous=True)
    voice = SimpleNamespace(wake_words=["декстор", "дек"])
    advanced = SimpleNamespace(max_http_response_kb=64)


def build_router(tmp_path, confirm=None):
    store = DataStore(Database(tmp_path / "router.sqlite"))
    executor = ActionExecutor(lambda: Config)

    def context_factory():
        return ActionContext(
            config_provider=lambda: Config,
            store=store,
            system=FakeSystem(),
            apps=FakeApps(),
            sites=FakeSites(),
            tts=FakeTTS(),
            confirm=confirm,
        )

    commands = CommandService(store, executor, lambda: Config)
    scenarios = ScenarioService(store, executor, lambda: Config)
    commands.scenario_service = scenarios
    scenarios.command_service = commands
    commands.context_factory = context_factory
    scenarios.context_factory = context_factory
    builtin = BuiltinService(FakeSystem(), FakeApps(), FakeSites(), FakeTTS())
    router = CommandRouter(
        store,
        builtin,
        commands,
        scenarios,
        lambda: Config,
        confirm=confirm,
    )
    return store, commands, scenarios, router


def test_builtin_route(tmp_path):
    store, _commands, _scenarios, router = build_router(tmp_path)
    result = asyncio.run(router.route_text("открой ютуб"))
    assert result.kind == RouteKind.BUILTIN
    assert result.result is not None and result.result.success

    result = asyncio.run(router.route_text("открой яндекс музыку"))
    assert result.kind == RouteKind.BUILTIN
    assert result.result is not None and result.result.success
    store.close()


def test_builtin_dangerous_confirmation_denied(tmp_path):
    calls = []

    async def deny(title, text):
        calls.append((title, text))
        return False

    store, _commands, _scenarios, router = build_router(tmp_path, deny)
    result = asyncio.run(router.route_text("выключи компьютер"))
    assert result.kind == RouteKind.BUILTIN
    assert result.result is not None and not result.result.success
    assert calls and "Выключить" in calls[0][1]
    store.close()


def test_remote_dangerous_commands_are_confirmed_even_if_local_setting_off(tmp_path):
    old = Config.general.confirm_dangerous
    Config.general.confirm_dangerous = False
    calls = []

    async def deny(title, text):
        calls.append(text)
        return False

    store, _commands, _scenarios, router = build_router(tmp_path, deny)
    try:
        remote = asyncio.run(router.route_text("закрой окно", source="remote"))
        assert calls and "Закрыть" in calls[0]
        assert remote.result is not None and not remote.result.success

        calls.clear()
        asyncio.run(router.route_text("закрой окно", source="text"))
        assert calls == []
    finally:
        Config.general.confirm_dangerous = old
        store.close()


def test_user_command_and_scenario(tmp_path):
    store, commands, scenarios, router = build_router(tmp_path)
    commands.register(
        UserCommand(
            name="Работа",
            trigger_type=TriggerType.PHRASE,
            trigger_value="работа",
            actions=[ActionSpec(type=ActionType.NOTIFY, params={"message": "work"})],
        )
    )
    result = asyncio.run(router.route_text("работа"))
    assert result.kind == RouteKind.COMMAND
    assert result.command_name == "Работа"

    scenario = scenarios.register(
        Scenario(
            name="Утро",
            trigger=TriggerSpec(type=TriggerType.PHRASE, value="доброе утро"),
            steps=[ActionSpec(type=ActionType.NOTIFY, params={"message": "morning"})],
        )
    )
    result = asyncio.run(router.route_text("доброе утро"))
    assert result.kind == RouteKind.SCENARIO
    assert result.scenario_id == scenario.id
    store.close()


def test_automation_gets_target_window_but_desktop_does_not(tmp_path):
    class CaptureBuiltin:
        apps = FakeApps()
        sites = FakeSites()

        def __init__(self):
            self.intents = []

        async def execute(self, intent):
            self.intents.append(intent)
            return ExecutionResult.ok("ok")

    async def allow(title, text):
        return True

    store, _commands, _scenarios, router = build_router(tmp_path, allow)
    fake = CaptureBuiltin()
    router.builtin = fake
    asyncio.run(router.route_text("введи привет", target_window="Telegram"))
    assert fake.intents[-1].args["window"] == "Telegram"

    asyncio.run(router.route_text("нажми кнопку роблокс", target_window="Program Manager"))
    assert "window" not in fake.intents[-1].args
    store.close()


def test_ai_fallback_and_wake_word(tmp_path):
    store, _commands, _scenarios, router = build_router(tmp_path)
    result = asyncio.run(router.route_text("расскажи шутку"))
    assert result.kind == RouteKind.AI
    result = asyncio.run(router.route_text("Декстор, расскажи шутку"))
    assert result.kind == RouteKind.AI
    assert result.text == "расскажи шутку"
    store.close()


def test_schedule_and_startup_targets(tmp_path):
    store, commands, scenarios, router = build_router(tmp_path)
    commands.register(
        UserCommand(
            name="Cron command",
            trigger_type=TriggerType.SCHEDULE,
            trigger_value="0 9 * * 1-5",
            actions=[ActionSpec(type=ActionType.NOTIFY, params={"message": "x"})],
        )
    )
    scenarios.register(
        Scenario(
            name="Cron scenario",
            trigger=TriggerSpec(type=TriggerType.SCHEDULE, value="0 18 * * *", cron="0 18 * * *"),
            steps=[ActionSpec(type=ActionType.NOTIFY, params={"message": "x"})],
        )
    )
    scenarios.register(
        Scenario(
            name="Startup scenario",
            trigger=TriggerSpec(type=TriggerType.APP_START, value=""),
            steps=[ActionSpec(type=ActionType.NOTIFY, params={"message": "x"})],
        )
    )
    schedule = router.schedule_targets()
    assert any(kind == "command" for kind, _ in schedule)
    assert any(kind == "scenario" for kind, _ in schedule)
    startup = router.startup_targets()
    assert any(kind == "scenario" and target.name == "Startup scenario" for kind, target in startup)
    store.close()
