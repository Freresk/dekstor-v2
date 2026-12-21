from __future__ import annotations

import sys
import types
from types import SimpleNamespace

from dekstor_v2.integrations.system.automation import UIAutomationService


class FakeControl:
    def __init__(self, name: str, kind: str = "ButtonControl", children=()):
        self.Name = name
        self.ControlTypeName = kind
        self._children = list(children)

    def GetChildren(self):
        return list(self._children)


def test_type_text_send_presses_enter():
    class FakeAuto:
        def __init__(self):
            self.keys = []

        def SendKeys(self, text, waitTime=0.02):
            self.keys.append(text)

    class Service(UIAutomationService):
        def __init__(self):
            self.fake = FakeAuto()

        def _auto(self):
            return self.fake

        def _top_window(self, auto):
            return None

    service = Service()
    message, data = service.type_text("привет", send=True)
    assert service.fake.keys == ["привет", "{Enter}"]
    assert data["send"] is True
    assert "Отправил" in message


def test_video_hotkeys_work_only_for_youtube(monkeypatch):
    pressed = []
    fake = types.SimpleNamespace(
        press=lambda key: pressed.append((key,)),
        hotkey=lambda *combo: pressed.append(tuple(combo)),
    )
    monkeypatch.setitem(sys.modules, "pyautogui", fake)
    service = object.__new__(UIAutomationService)
    monkeypatch.setattr(service, "_ensure_foreground", lambda target: None)

    youtube = SimpleNamespace(Name="(6) Видео — YouTube - Google Chrome")
    result = service._hotkey_fallback("следующее видео", youtube)
    assert result is not None and pressed == [("shift", "n")]

    pressed.clear()
    browser = SimpleNamespace(Name="Поиск в Google - Google Chrome")
    assert service._hotkey_fallback("следующее видео", browser) is None
    assert pressed == []

    result = service._hotkey_fallback("закрыть окно", youtube)
    assert result is not None and pressed == [("alt", "f4")]
    result = service._hotkey_fallback("закрыть вкладку", youtube)
    assert result is not None and pressed[-1] == ("ctrl", "w")


def test_ui_control_search_is_case_insensitive():
    button = FakeControl("Сохранить", "ButtonControl")
    window = FakeControl("Документ — Word", "WindowControl", [button])
    found = UIAutomationService._find_casefold(window, "сохранить")
    assert found is button
    assert UIAutomationService._find_casefold(window, "отмена") is None
