from __future__ import annotations

import asyncio
from types import SimpleNamespace

from dekstor_v2.core.actions import ActionContext, ActionExecutor, collect_dangerous, confirm_dangerous
from dekstor_v2.core.models import ActionSpec, ActionType
from dekstor_v2.integrations.apps.manager import AppManager
from dekstor_v2.integrations.sites.service import SiteService


class FakeSystem:
    def __init__(self):
        self.calls = []

    def run(self, operation, **params):
        self.calls.append((operation, params))
        return f"system:{operation}", {"operation": operation}


class FakeApps:
    def __init__(self):
        self.calls = []

    def launch(self, name, args=None, working_dir=""):
        self.calls.append((name, args))
        return f"app:{name}", {"name": name}

    def action(self, app, action, **params):
        return f"{app}:{action}", {"app": app}


class FakeSites:
    def __init__(self):
        self.urls = []

    def open_url(self, url):
        self.urls.append(url)
        return f"url:{url}", {"url": url}


class FakeTTS:
    def __init__(self):
        self.spoken = []

    async def speak_async(self, text, voice=None):
        self.spoken.append(text)


class Config:
    general = SimpleNamespace(confirm_dangerous=True)
    advanced = SimpleNamespace(max_http_response_kb=64)
    voice = SimpleNamespace(tts_engine="sapi5")


def make_context(confirm=None):
    return ActionContext(
        config_provider=lambda: Config,
        system=FakeSystem(),
        apps=FakeApps(),
        sites=FakeSites(),
        tts=FakeTTS(),
        confirm=confirm,
    )


def test_validate_url_repairs_double_scheme():
    assert (
        SiteService.validate_url("https://https://www.youtube.com/")
        == "https://www.youtube.com/"
    )


def test_app_path_without_exe_suffix(tmp_path):
    target = tmp_path / "Tanki.exe"
    target.write_bytes(b"")
    path, _, _ = AppManager().resolve(str(tmp_path / "Tanki"))
    assert path == target


def test_action_chain_and_template():
    context = make_context()
    context.values["query"] = "котики"
    actions = [
        ActionSpec(type=ActionType.OPEN_URL, params={"url": "https://youtube.com/results?q={query}"}),
        ActionSpec(type=ActionType.DELAY, params={"ms": 1}),
        ActionSpec(type=ActionType.RUN_APP, params={"name": "steam"}),
        ActionSpec(type=ActionType.NOTIFY, params={"message": "готово"}),
    ]
    result = asyncio.run(ActionExecutor(lambda: Config).execute(actions, context))
    assert result.success
    assert context.sites.urls == ["https://youtube.com/results?q=котики"]
    assert context.apps.calls[0][0] == "steam"
    assert len(result.action_results) == 4


def test_condition_then_branch_and_last_result():
    context = make_context()
    actions = [
        ActionSpec(type=ActionType.SYSTEM, params={"operation": "task_manager"}),
        ActionSpec(
            type=ActionType.CONDITION,
            params={
                "expression": "last.success and contains(last.message, 'system')",
                "then": [{"type": "notify", "params": {"message": "ok"}}],
                "else": [{"type": "notify", "params": {"message": "no"}}],
            },
        ),
    ]
    result = asyncio.run(ActionExecutor(lambda: Config).execute(actions, context))
    assert result.success
    assert result.action_results[-1]["data"]["condition"] is True


def test_dangerous_actions_requires_confirmation():
    actions = [ActionSpec(type=ActionType.SYSTEM, params={"operation": "shutdown"})]
    assert collect_dangerous(actions) == ["shutdown"]
    shell_action = ActionSpec(
        type=ActionType.RUN_APP,
        params={"name": r"C:\Windows\System32\cmd.exe"},
    )
    assert collect_dangerous([shell_action]) == ["запуск оболочки cmd.exe"]
    context = make_context()

    async def deny(title, text):
        return False

    context.confirm = deny
    assert asyncio.run(confirm_dangerous(actions, context)) is False

    async def allow(title, text):
        return True

    context.confirm = allow
    assert asyncio.run(confirm_dangerous(actions, context)) is True


def test_failure_stops_chain_unless_continue():
    context = make_context()
    actions = [
        ActionSpec(type=ActionType.SYSTEM, params={"operation": "unknown"}),
        ActionSpec(type=ActionType.NOTIFY, params={"message": "never"}),
    ]
    context.system.run = lambda operation, **params: (_ for _ in ()).throw(RuntimeError("nope"))
    result = asyncio.run(ActionExecutor(lambda: Config).execute(actions, context))
    assert result.success is False
    assert len(result.action_results) == 1
