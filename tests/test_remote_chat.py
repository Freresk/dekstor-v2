from __future__ import annotations

import asyncio
from types import SimpleNamespace

from dekstor_v2.integrations.remote import RemoteCommand, RemoteReply
from dekstor_v2.ui import controller as controller_module
from dekstor_v2.ui.controller import (
    _REMOTE_WATCH_OFF_RE,
    _REMOTE_WATCH_ON_RE,
    AppController,
)


def make_controller(tmp_path):
    controller = AppController.__new__(AppController)
    controller._shutting_down = False
    controller._processing = False
    controller._ai_busy = False
    controller._command_processing = False
    controller._command_target_window = ""
    traces = []
    system_calls = []
    shot = tmp_path / "screenshot.png"
    shot.write_bytes(b"png")

    class FakeSystem:
        def run(self, operation, **params):
            system_calls.append((operation, params))
            return "Скриншот сохранён", {"path": str(shot)}

    controller.ctx = SimpleNamespace(
        system=FakeSystem(),
        router=SimpleNamespace(app_aliases=lambda: [], site_aliases=lambda: []),
    )
    controller._resolve_target_window = lambda: "Test Window"
    controller._append_trace = lambda trace: traces.append(trace)
    controller._capture_remote = lambda text: AppController._capture_remote(controller, text)
    return controller, traces, system_calls, shot


def test_remote_screenshot_returns_attachment():
    async def scenario(tmp_path):
        controller, traces, calls, shot = make_controller(tmp_path)
        result = await controller.handle_remote_command("сделай скриншот", None)
        assert isinstance(result, RemoteReply)
        assert result.text == "Скриншот экрана"
        assert result.attachments == [shot]
        assert calls and calls[0][0] == "screenshot"
        assert traces and traces[-1].success and traces[-1].steps == ["system"]

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(scenario(Path(directory)))


def test_remote_attachment_goes_to_ai_chat():
    async def scenario(tmp_path):
        controller, _traces, _calls, _shot = make_controller(tmp_path)
        attachment = tmp_path / "vacation.jpg"
        attachment.write_bytes(b"jpg")
        seen = []

        async def fake_ask_ai(text, attachments=None):
            seen.append((text, list(attachments or [])))
            sink = controller_module._remote_capture.get()
            assert sink is not None
            sink.append("На фото — пляж и море.")

        controller._ask_ai = fake_ask_ai
        result = await controller.handle_remote_command(
            RemoteCommand(text="что на фото?", attachments=[attachment]), None
        )
        assert result == "На фото — пляж и море."
        assert seen == [("что на фото?", [attachment])]

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(scenario(Path(directory)))


def test_remote_question_detection():
    assert AppController._is_remote_chat_question("Что такое квантовая физика?")
    assert AppController._is_remote_chat_question("Расскажи анекдот")
    assert AppController._is_remote_chat_question("как приготовить борщ")
    assert not AppController._is_remote_chat_question("сделай скриншот")
    assert not AppController._is_remote_chat_question("открой YouTube")
    assert not AppController._is_remote_chat_question("закрой окно")


def test_remote_show_screen_returns_screenshot_attachment():
    import tempfile
    from pathlib import Path

    async def scenario(tmp_path):
        controller, _traces, calls, shot = make_controller(tmp_path)
        for phrase in ("покажи экран", "/screen", "что на экране?", "пришли скриншот"):
            result = await controller.handle_remote_command(phrase, None)
            assert isinstance(result, RemoteReply), phrase
            assert result.attachments == [shot], phrase
        assert calls and all(call[0] == "screenshot" for call in calls)

    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(scenario(Path(directory)))


def test_remote_watch_command_patterns():
    for phrase in ("/watch on", "/watch", "следи за экраном", "наблюдай за экраном", "показывай экран", "включи наблюдение"):
        assert _REMOTE_WATCH_ON_RE.match(phrase), phrase
    for phrase in ("/watch off", "останови наблюдение", "прекрати слежку", "не следи за экраном", "стоп наблюдение"):
        assert _REMOTE_WATCH_OFF_RE.match(phrase), phrase
    # A regular screenshot request must not start watch mode.
    assert not _REMOTE_WATCH_ON_RE.match("сделай скриншот")
    assert not _REMOTE_WATCH_OFF_RE.match("покажи экран")


def test_remote_watch_loop_sends_screenshot_and_stops():
    import tempfile
    from pathlib import Path

    async def scenario(tmp_path):
        controller, _traces, _calls, shot = make_controller(tmp_path)
        sent = []

        class FakeRemote:
            connected = True

            async def send_photo(self, path, caption=""):
                sent.append((Path(path), caption))
                controller._remote_watch_active = False
                return True

        controller.remote_service = FakeRemote()
        controller._remote_watch_active = True
        await controller._remote_watch_loop()
        assert sent and sent[0][0] == shot
        assert "Экран" in sent[0][1]
        assert controller._remote_watch_active is False

    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(scenario(Path(directory)))
