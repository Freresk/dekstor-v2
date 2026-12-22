from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from dekstor_v2.core.actions import ActionExecutor
from dekstor_v2.core.command_service import CommandService
from dekstor_v2.core.models import ActionSpec, ActionType, UserCommand
from dekstor_v2.core.scenario_service import ScenarioService
from dekstor_v2.integrations.apps.manager import AppManager
from dekstor_v2.settings.autostart import AutostartManager
from dekstor_v2.settings.config import ConfigStore
from dekstor_v2.storage.db import DataStore
from dekstor_v2.ui.automation_editors import ActionEditorDialog, CommandEditorDialog, ScenarioEditorDialog
from dekstor_v2.ui.controller import AppController
from dekstor_v2.ui.main_window import MainWindow
from dekstor_v2.ui.widgets import ChatView, MessageBubble, QuickActions
from dekstor_v2.ui.connector_dialogs import EmailAccountDialog
from dekstor_v2.ui.settings_dialog import SettingsDialog
from dekstor_v2.voice.tts import TTSService, safe_speech_text


class FakeSTT:
    def status(self):
        return SimpleNamespace(available=False, model_path="", message="Модель не найдена")

    def input_devices(self):
        return [{"index": 0, "name": "Микрофон", "channels": 1, "hostapi": 0}]

    def open_model_page(self):
        pass


class FakeTTS:
    def voices(self, engine=None):
        return ["Системный голос", "Другой голос"]

    def speak(self, text, voice=None):
        pass


def make_services(tmp_path):
    config_store = ConfigStore()
    config = config_store.load()
    store = DataStore()
    executor = ActionExecutor(lambda: config)
    commands = CommandService(store, executor, lambda: config)
    scenarios = ScenarioService(store, executor, lambda: config)
    commands.scenario_service = scenarios
    scenarios.command_service = commands
    return config_store, config, store, commands, scenarios


def test_speech_never_reads_urls_or_paths():
    assert safe_speech_text("Открываю https://youtube.com/watch?v=1") == "Открываю"
    assert safe_speech_text("Проводник открыт. Папка: C:\\Users\\PC\\Documents\\report.pdf") == "Проводник открыт."
    assert safe_speech_text("Скриншот сохранён: C:\\Users\\PC\\Pictures\\screen.png (скопирован в буфер)") == "Скриншот сохранён"
    assert safe_speech_text("Открываю проект в VS Code: C:\\Games\\My Project") == "Открываю проект в VS Code"
    assert safe_speech_text("Открыл файл report.pdf") == "Открыл"
    assert safe_speech_text("C:\\Users\\PC\\secret.txt") == ""
    assert safe_speech_text("Ссылка: https://example.com/page") == ""
    assert safe_speech_text("Просто текст без ссылок.") == "Просто текст без ссылок."


def test_voice_test_bypasses_edge_cooldown(qtbot):
    import time

    config = SimpleNamespace(
        voice=SimpleNamespace(
            tts_enabled=True, tts_engine="edge", tts_gender="male",
            tts_voice="ru-RU-DmitryNeural", tts_rate=0, tts_volume=1.0,
            tts_pitch=0, custom_phrases={},
        )
    )
    service = TTSService(lambda: config)
    calls = []
    service._speak_edge = lambda text, voice, cfg: calls.append(("edge", voice)) or voice
    service._speak_sapi5 = lambda text, voice, cfg: calls.append(("sapi5", voice))
    service._edge_retry_at = time.monotonic() + 300
    service._speak_blocking("проверка", "ru-RU-DmitryNeural", "edge", False)
    assert calls[-1][0] == "sapi5"
    service._speak_blocking("проверка", "ru-RU-DmitryNeural", "edge", True)
    assert calls[-1] == ("edge", "ru-RU-DmitryNeural")


def test_screen_question_detection_for_voice_asr():
    for phrase in (
        "что на экране",
        "что она экране",
        "что у меня на экране",
        "что сейчас на экране?",
        "посмотри на экран",
        "прочитай экран",
        "что ты видишь",
    ):
        assert AppController._is_screen_question(phrase), phrase
    for phrase in ("который час", "что происходит", "что делать с экраном"):
        assert not AppController._is_screen_question(phrase), phrase


def test_email_account_dialog_requires_password_and_returns_account(qtbot, monkeypatch):
    import dekstor_v2.ui.connector_dialogs as connector_dialogs

    monkeypatch.setattr(connector_dialogs.QMessageBox, "warning", lambda *a, **k: None)
    dialog = EmailAccountDialog()
    qtbot.addWidget(dialog)
    dialog.email.setText("user@yandex.ru")
    dialog.host.setText("imap.yandex.ru")
    dialog.port.setText("993")
    dialog._accept()
    assert dialog.result_account is None
    dialog.password.setText("app-password")
    dialog._accept()
    assert dialog.result_account is not None
    assert dialog.result_account["email"] == "user@yandex.ru"
    assert dialog.result_account["imap_host"] == "imap.yandex.ru"
    assert dialog.result_account["password"] == "app-password"


def test_digest_command_detection():
    for phrase in ("сводка дня", "Сводка дня!", "собери сводку", "что нового"):
        assert AppController._is_digest_command(phrase), phrase
    assert not AppController._is_digest_command("который час")


def test_command_channel_dispatches_screen_question():
    class FakeController:
        _command_processing = False
        _shutting_down = False
        _is_screen_question = staticmethod(AppController._is_screen_question)

        def __init__(self):
            self.calls = []

        def submit_screen_question(self, text):
            self.calls.append(text)

    fake = FakeController()
    AppController.submit_command_text(fake, "что она экране")
    assert fake.calls == ["что она экране"]
    assert fake._command_processing is False


def test_welcome_suggestion_emits_signal(qtbot):
    view = ChatView()
    qtbot.addWidget(view)
    received = []
    view.suggestion.connect(received.append)
    view._suggest("Который час")
    assert received == ["Который час"]


def test_main_window_construction(qtbot, tmp_path):
    config_store, config, store, commands, scenarios = make_services(tmp_path)
    window = MainWindow(config, store, commands, scenarios)
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(50)
    assert window.stack.count() == 3
    quick_buttons = [button.text() for button in window.chat_page.quick.findChildren(QPushButton)]
    assert "YouTube" in quick_buttons
    assert "Сводка дня" not in quick_buttons
    assert window.chat_page.model_combo.currentText() == "deepseek-chat"
    window.chat_page.chat.add_message("user", "Привет")
    window.chat_page.chat.begin_stream("Dekstor")
    window.chat_page.chat.append_delta("Здравствуйте")
    window.chat_page.chat.finish_stream()
    assert window.chat_page.chat.count() == 2
    window.chat_page.clear_chat()
    assert window.chat_page.chat.count() == 0
    store.close()


def test_assistant_bubble_has_no_model_badge(qtbot):
    bubble = MessageBubble("assistant", "Ответ", "deepseek-chat")
    qtbot.addWidget(bubble)
    labels = [label.text() for label in bubble.findChildren(QLabel)]
    assert "Dekstor" in labels
    assert "deepseek-chat" not in labels


def test_quick_actions_can_be_customised(qtbot):
    view = QuickActions()
    qtbot.addWidget(view)
    received = []
    view.action_sent.connect(received.append)
    view.set_actions(
        [
            {"icon": "bolt", "text": "Моя команда", "prompt": "__command__:7"},
            {"icon": "search", "text": "Поиск", "prompt": "Найди котиков"},
        ]
    )
    buttons = view.findChildren(QPushButton)
    assert [button.text() for button in buttons] == ["Моя команда", "Поиск"]
    buttons[0].click()
    assert received == ["__command__:7"]


def test_command_and_scenario_editors(qtbot, tmp_path):
    config_store, config, store, commands, scenarios = make_services(tmp_path)
    command_dialog = CommandEditorDialog(
        scenarios=store.scenarios.list(),
        commands=[],
        app_names=["steam", "vscode"],
    )
    qtbot.addWidget(command_dialog)
    assert command_dialog.actions_editor.list.count() == 0
    command_dialog.name_edit.setText("Тест")
    command_dialog.trigger_editor.phrase.setText("тест")
    command_dialog.actions_editor._append(
        ActionSpec(type=ActionType.NOTIFY, params={"message": "ok"})
    )
    command_dialog._accept()
    assert command_dialog.command is not None
    assert command_dialog.command.name == "Тест"

    scenario_dialog = ScenarioEditorDialog(
        scenarios=store.scenarios.list(),
        commands=[],
        app_names=["steam"],
    )
    qtbot.addWidget(scenario_dialog)
    scenario_dialog.name_edit.setText("Сценарий")
    scenario_dialog.trigger_editor.phrase.setText("сценарий")
    scenario_dialog.actions_editor._append(
        ActionSpec(type=ActionType.DELAY, params={"ms": 10})
    )
    scenario_dialog._accept()
    assert scenario_dialog.scenario is not None
    store.close()


def test_action_editor_and_settings_dialog(qtbot, tmp_path):
    config_store, config, store, commands, scenarios = make_services(tmp_path)
    action_dialog = ActionEditorDialog(
        ActionSpec(type=ActionType.OPEN_URL, params={"url": "https://example.com"}),
        scenarios=store.scenarios.list(),
        commands=[],
        app_names=[],
    )
    qtbot.addWidget(action_dialog)
    assert action_dialog.type_combo.currentData() == ActionType.OPEN_URL
    action_dialog._accept()
    assert action_dialog.result_action is not None
    assert action_dialog.result_action.params["url"] == "https://example.com"

    app_manager = AppManager(store.apps, lambda: config)
    settings = SettingsDialog(
        config,
        None,
        FakeSTT(),
        FakeTTS(),
        app_manager,
        config_store,
        AutostartManager(),
        None,
        store=store,
    )
    qtbot.addWidget(settings)
    # Release 2.2: fewer tabs — quick actions moved into Общие; commands+scenarios
    # merged into Автоматизация; journal+privacy merged; V3 operator renamed Агент.
    assert settings.stack.count() == 10
    page_names = [name for name, _page in settings._pages]
    assert page_names == [
        "Общие", "Голос", "ИИ", "Агент", "Удалённое управление (VK)",
        "Подключения", "Автоматизация", "Журнал и приватность", "Интеграции", "О программе",
    ]
    assert settings.ai_model.count() == 3
    settings._set_custom_phrases({"привет": "C:/sounds/hello.wav"})
    assert settings._custom_phrases() == {"привет": "C:/sounds/hello.wav"}
    values = settings._collect()
    assert "connectors" in values
    assert values["connectors"]["news_limit"] == 5
    assert values["connectors"]["steam_id"] == ""
    assert "remote" in values
    assert values["remote"]["enabled"] is False
    assert values["remote"]["vk_community_id"] == 0
    store.close()
