"""Release 2.2 checks: version/branding, short speech, local model selection."""

from __future__ import annotations

import asyncio


def test_release_22_version_and_branding():
    import dekstor_v2
    from dekstor_v2 import constants

    assert dekstor_v2.__version__ == "2.2.0-test.6"
    assert constants.APP_NAME == "Dekstor 2.2 Test"
    assert constants.APP_SHORT_NAME == "Dekstor 2.2"
    # Internal identifiers must stay stable to keep existing test config/data.
    assert constants.APP_ID == "DekstorV3Test"
    assert constants.KEYRING_SERVICE == "DekstorV3Test"


def test_short_action_speech_for_chains_and_failures():
    from dekstor_v2.voice.tts import short_action_speech

    short = short_action_speech("Открыл «Калькулятор» — окно «Калькулятор».", steps=["instant:open_app"])
    assert short == "Открыл «Калькулятор» — окно «Калькулятор»."
    chain = short_action_speech(
        "Файл Alpha (alpha.txt) в окне «V3UiaTest — проводник» выделен — строка подсвечена, "
        "в строке состояния указано «Выбран 1 элемент: 10 байт».",
        steps=["agent:tool", "agent:tool", "agent:click", "agent:tool", "agent:key", "agent:done"],
    )
    assert chain == "Готово. Действий: 6."
    assert short_action_speech("Не удалось: окно не найдено", success=False) == "Не получилось."
    assert short_action_speech("Пользователь отменил действие.", success=False) == "Отменено."
    assert short_action_speech("Действие запрещено политикой безопасности.", success=False) == "Действие запрещено."
    long_one = short_action_speech("Очень длинный рассказ. " * 20, steps=["agent:done"])
    assert long_one == "Готово."
    assert len(chain) <= 40


def test_pick_ollama_model_and_skydive_adapter():
    from dekstor_v2.integrations.ai_chat.ollama import pick_ollama_model
    from dekstor_v2.operator.local_model import OllamaSkydiveAdapter

    assert pick_ollama_model("qwen2.5:7b", ["ornith:9b", "gemma4:e2b"]) == "gemma4:e2b"
    assert pick_ollama_model("gemma4:e2b", ["ornith:9b", "gemma4:e2b"]) == "gemma4:e2b"
    assert pick_ollama_model("gemma4", ["gemma4:e2b"]) == "gemma4:e2b"
    assert pick_ollama_model("custom", []) == "custom"

    class FakeOllama:
        def __init__(self):
            self.calls = []

        async def image_blocks(self, paths):
            self.calls.append(("image_blocks", list(paths)))
            return (["aW1hZ2U="], ["shot"])

        async def complete(self, messages, **kwargs):
            self.calls.append(("complete", kwargs))
            assert "data:image/jpeg;base64,aW1hZ2U=" in str(messages)
            return '{"action":"done","summary":"ok"}'

    fake = FakeOllama()
    adapter = OllamaSkydiveAdapter(fake, model="gemma4:e2b")

    async def scenario():
        blocks, uploaded = await adapter.attachment_blocks(["screen.png"])
        assert uploaded == [] and any(b.get("type") == "image_url" for b in blocks)
        raw = await adapter.complete(
            [{"role": "user", "content": blocks}], model="deepseek-flash",
            max_tokens=900, response_format={"type": "json_object"},
        )
        assert "done" in raw

    asyncio.run(scenario())
    assert fake.calls[0][0] == "image_blocks"
    assert fake.calls[1][1]["model"] == "gemma4:e2b"


def test_agent_stop_phrase_and_active_overlay_request(monkeypatch):
    from dekstor_v2.ui import agent_overlay
    from dekstor_v2.ui.controller import AppController

    assert AppController._is_agent_stop_phrase("стоп")
    assert AppController._is_agent_stop_phrase("Остановись!")
    assert AppController._is_agent_stop_phrase("отмена")
    assert not AppController._is_agent_stop_phrase("стоп что-то ещё")

    class FakeProxy:
        stop_requested = False
        paused = True
        pause_auto = True

        def request_stop(self):
            self.stop_requested = True
            self.paused = False
            self.pause_auto = False

    proxy = FakeProxy()
    monkeypatch.setattr(agent_overlay, "_ACTIVE_PROXY", proxy)
    assert agent_overlay.request_active_overlay_stop() is True
    assert proxy.stop_requested is True and proxy.paused is False
    monkeypatch.setattr(agent_overlay, "_ACTIVE_PROXY", None)
    assert agent_overlay.request_active_overlay_stop() is False


def test_tanki_name_resolution_never_selects_most():
    from dekstor_v2.operator.vision import _is_tanki_alias

    for name in ("Мир танков", "танки", "Tanki", "Tanki Online", "танк"):
        assert _is_tanki_alias(name) is True, name
    # «Most Tanki» — другая игра Lesta (Tanki.Most.exe), не «Мир танков».
    for name in ("Most Tanki", "мост", "Lesta Game Center", "Tanki.Most"):
        assert _is_tanki_alias(name) is False, name


def test_youtube_video_window_title_detection():
    from dekstor_v2.operator.agent import _title_has_youtube_video

    assert _title_has_youtube_video("Верните мамонта - YouTube - Google Chrome")
    assert _title_has_youtube_video("(7) Новый ролик - YouTube - Google Chrome")
    assert not _title_has_youtube_video("(7) YouTube - Google Chrome")
    assert not _title_has_youtube_video("YouTube - Google Chrome")
    assert not _title_has_youtube_video("Gmail - Google Chrome")


def test_youtube_next_is_fast_instant_command():
    from dekstor_v2.operator.instant import match_instant

    for phrase in (
        "включи следующее видео",
        "открой следующее видео на ютубе",
        "включи следующее видео в гугл хроме",
        "давай следующее видео",
        "следующее видео",
    ):
        cmd = match_instant(phrase)
        assert cmd is not None and cmd.kind == "youtube_next_video", phrase
    assert match_instant("открой ютуб").kind == "open_url"


def test_youtube_ordinal_is_distinct_from_next():
    from dekstor_v2.operator.instant import match_instant

    assert match_instant("включи следующее видео").kind == "youtube_next_video"
    for phrase, number in (
        ("включи второе видео", 2),
        ("открой второй ролик", 2),
        ("включи 2-е видео на ютубе", 2),
        ("включи третье видео", 3),
        ("включи шестое видео", 6),
        ("открой 6-е видео", 6),
        ("включи десятое видео", 10),
    ):
        cmd = match_instant(phrase)
        assert cmd is not None and cmd.kind == "youtube_video_by_index", phrase
        assert cmd.args.get("index") == number, phrase


def test_youtube_chat_and_voice_are_short_without_window_suffix():
    from dekstor_v2.operator.agent import _clean_youtube_window_title
    from dekstor_v2.voice.tts import short_action_speech

    assert _clean_youtube_window_title(
        "(7) ЗАШКВАРНЫЕ ИНСТРУМЕНТЫ ЧТОБЫ ВЫЖИТЬ - YouTube - Google Chrome"
    ) == "ЗАШКВАРНЫЕ ИНСТРУМЕНТЫ ЧТОБЫ ВЫЖИТЬ"
    assert _clean_youtube_window_title("(7) Верните мамонта - YouTube - Google Chrome") == "Верните мамонта"
    assert short_action_speech(
        "Следующее видео: «ЗАШКВАРНЫЕ ИНСТРУМЕНТЫ ЧТОБЫ ВЫЖИТЬ».",
        steps=["instant:youtube_next_video"],
    ) == "Следующее видео."
    assert short_action_speech(
        "Шестое видео: «Очень длинное название ролика».",
        steps=["instant:youtube_video_by_index"],
    ) == "Видео включено."
