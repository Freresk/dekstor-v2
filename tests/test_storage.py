from __future__ import annotations

from datetime import datetime, timezone

from dekstor_v2.core.models import (
    ActionSpec,
    ActionType,
    ChatMessage,
    Scenario,
    SiteEntry,
    TriggerSpec,
    TriggerType,
    UserCommand,
)
from dekstor_v2.storage.db import Database, DataStore


def make_store(tmp_path) -> DataStore:
    store = DataStore(Database(tmp_path / "test.sqlite"))
    return store


def test_seed_and_schema(tmp_path):
    store = make_store(tmp_path)
    assert len(store.sites.list()) >= 10
    assert store.sites.find("яндекс музыка") is not None
    assert {scenario.name for scenario in store.scenarios.list()} >= {"Работа", "Утро", "Игры", "Ночь"}
    assert store.scenarios.list()[0].enabled is False
    assert store.database.scalar("PRAGMA user_version") == 3
    store.close()


def test_command_crud_roundtrip(tmp_path):
    store = make_store(tmp_path)
    command = store.commands.create(
        UserCommand(
            name="YouTube",
            trigger_type=TriggerType.PHRASE,
            trigger_value="ютуб",
            actions=[
                ActionSpec(type=ActionType.OPEN_URL, params={"url": "https://youtube.com"}),
                ActionSpec(type=ActionType.DELAY, params={"ms": 200}),
            ],
        )
    )
    assert command.id is not None
    loaded = store.commands.get(command.id)
    assert loaded is not None
    assert loaded.name == "YouTube"
    assert loaded.actions[0].type == ActionType.OPEN_URL
    loaded.name = "YouTube 2"
    store.commands.update(loaded)
    assert store.commands.find_by_name("YouTube 2").name == "YouTube 2"
    assert store.commands.set_enabled(command.id, False) is None
    assert store.commands.list(enabled_only=True) == []
    assert store.commands.delete(command.id) is True
    store.close()


def test_scenario_json_roundtrip(tmp_path):
    store = make_store(tmp_path)
    scenario = store.scenarios.create(
        Scenario(
            name="Сложный",
            description="test",
            trigger=TriggerSpec(type=TriggerType.HOTKEY, value="ctrl+alt+t", hotkey="ctrl+alt+t"),
            steps=[
                ActionSpec(
                    type=ActionType.CONDITION,
                    params={
                        "expression": "last.success",
                        "then": [{"type": "notify", "params": {"message": "ok"}}],
                        "else": [],
                    },
                )
            ],
        )
    )
    loaded = store.scenarios.get(scenario.id)
    assert loaded is not None
    assert loaded.trigger.type == TriggerType.HOTKEY
    assert loaded.steps[0].params["expression"] == "last.success"
    assert loaded.steps[0].params["then"][0]["type"] == "notify"
    store.close()


def test_sites_and_user_apps(tmp_path):
    store = make_store(tmp_path)
    site = store.sites.upsert(
        SiteEntry(name="Тест", url="https://example.com", aliases=["тест"], search_url="https://example.com/?q={query}")
    )
    assert store.sites.find("тест").id == site.id
    from dekstor_v2.core.models import AppEntry

    app = store.apps.upsert(AppEntry(name="MyApp", path="C:/Tools/MyApp.exe", aliases=["май"]))
    assert store.apps.find("май").name == "MyApp"
    assert store.apps.delete(app.id) is True
    store.close()


def test_chat_history_and_settings(tmp_path):
    store = make_store(tmp_path)
    store.chat.add(ChatMessage(role="user", content="привет", session_id="s1"))
    store.chat.add(ChatMessage(role="assistant", content="здравствуйте", session_id="s1"))
    recent = store.chat.recent("s1", 10)
    assert [message.role for message in recent] == ["user", "assistant"]
    assert store.chat.count("s1") == 2
    store.settings.set("window", {"width": 1280})
    assert store.settings.get("window")["width"] == 1280
    store.chat.clear("s1")
    assert store.chat.count("s1") == 0
    store.close()


def test_schema_two_adds_yandex_music_to_old_database(tmp_path):
    path = tmp_path / "old.sqlite"
    store = DataStore(Database(path))
    site = store.sites.find("яндекс музыка")
    assert site is not None and site.id is not None
    store.sites.delete(site.id)
    store.database.execute("PRAGMA user_version = 1")
    store.close()

    store = DataStore(Database(path))
    assert store.sites.find("яндекс музыка") is not None
    assert store.sites.find("дипсик") is not None
    assert store.database.scalar("PRAGMA user_version") == 3
    store.close()


def test_seed_is_idempotent(tmp_path):
    path = tmp_path / "same.sqlite"
    store = DataStore(Database(path))
    sites = len(store.sites.list())
    store.close()
    store = DataStore(Database(path))
    assert len(store.sites.list()) == sites
    store.close()
