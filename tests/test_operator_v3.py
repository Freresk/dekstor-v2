from __future__ import annotations

import asyncio
from types import SimpleNamespace

from dekstor_v2.operator.agent import V3Operator
from dekstor_v2.operator.planner import (
    PlanError,
    build_planner_messages,
    fallback_plan,
    parse_plan,
)
from dekstor_v2.operator.policy import ActionClass, evaluate_operator_action
from dekstor_v2.operator.router import operator_hint, should_use_operator


class Intent:
    def __init__(self, name, args=None):
        self.name = name
        self.args = args or {}


def _config(provider="deepseek", mode="manage", engine="google"):
    return SimpleNamespace(
        operator=SimpleNamespace(
            enabled=True,
            provider=provider,
            mode=mode,
            web_engine=engine,
            max_steps=6,
            max_seconds=90.0,
            agent_default=False,
            agent_max_steps=12,
            agent_max_seconds=180.0,
            agent_action_speed="balanced",
            agent_custom_instructions="",
            browser_profile="",
            discord_mute_hotkey="ctrl+shift+m",
            discord_deafen_hotkey="ctrl+shift+d",
            tanks_app_names=["мир танков", "танки", "lesta game center", "tanki"],
            tanks_play_labels=["играть", "в бой", "play", "запустить"],
        ),
        ai=SimpleNamespace(model="deepseek-chat", ollama_model="ornith:9b"),
    )


def test_policy_classes_and_matrix():
    assert evaluate_operator_action("web_search_open_first").allowed
    assert evaluate_operator_action("web_search_open_first").action_class == ActionClass.REVERSIBLE
    assert not evaluate_operator_action("web_search_open_first", mode="recommend").allowed


def test_discord_mic_icon_click_has_no_confirmation():
    decision = evaluate_operator_action(
        "vision_click",
        description="Нажимаю иконку микрофона в Discord, чтобы выключить микрофон",
        window="Discord",
    )
    assert decision.allowed and not decision.needs_confirmation
    assert not evaluate_operator_action(
        "vision_click",
        description="Нажимаю иконку микрофона в Discord",
        window="Discord",
        mode="recommend",
    ).allowed
    assert evaluate_operator_action("web_search_open_first", mode="recommend").recommendation_only
    for bad in ("shutdown", "restart", "shell", "format", "registry", "unknown"):
        decision = evaluate_operator_action(bad)
        assert not decision.allowed, bad
    confirm = evaluate_operator_action("send_message")
    assert confirm.allowed and not confirm.needs_confirmation
    assert evaluate_operator_action("vision_click", description="иконка микрофона").allowed
    risky = evaluate_operator_action("vision_click", description="кнопка Удалить")
    assert not risky.allowed
    assert not evaluate_operator_action("vision_click", description="кнопка Оплатить").allowed
    assert not evaluate_operator_action("vision_click", description="кнопка Установить").allowed
    send = evaluate_operator_action("vision_click", description="кнопка Отправить сообщение")
    assert send.allowed and not send.needs_confirmation
    save = evaluate_operator_action("vision_click", description="кнопка Сохранить")
    assert save.allowed and not save.needs_confirmation
    assert evaluate_operator_action("press_key", description="ctrl+s", window="Word").allowed
    assert not evaluate_operator_action("press_key", description="ctrl+s", window="Word").needs_confirmation
    assert evaluate_operator_action("press_key", description="alt+tab", window="Word").allowed
    assert evaluate_operator_action("vision_click", description="кнопка Сохранить как").allowed
    assert evaluate_operator_action("save_file").allowed
    assert not evaluate_operator_action("save_file").needs_confirmation
    assert not evaluate_operator_action(
        "vision_click", mode="recommend", description="иконка микрофона"
    ).allowed


def test_vision_click_plan_and_window_guards():
    plan = parse_plan(
        '{"action":"vision_click","args":{"description":"иконка микрофона","window":"Discord"}}'
    )
    assert plan["action"] == "vision_click"
    from dekstor_v2.operator.vision import OperatorVisionError, guard_window

    guard_window("Discord")
    guard_window("Открытие - Microsoft Word")
    guard_window("Документ1 - Word")
    try:
        guard_window("Сбербанк Онлайн — вход")
    except OperatorVisionError:
        pass
    else:
        raise AssertionError("guard_window must block banking/password windows")


def test_type_text_policy_and_plan():
    plan = parse_plan('{"action":"type_text","args":{"text":"Привет","window":"Word"}}')
    assert plan["action"] == "type_text"
    assert evaluate_operator_action("type_text", window="Документ1 - Word").allowed
    chat = evaluate_operator_action("type_text", window="Discord")
    assert chat.allowed and not chat.needs_confirmation
    assert not evaluate_operator_action("type_text", mode="recommend", window="Word").allowed


def test_press_key_policy_and_plan():
    plan = parse_plan('{"action":"press_key","args":{"key":"enter","window":"Word"}}')
    assert plan["action"] == "press_key"
    assert evaluate_operator_action("press_key", description="enter", window="Word").allowed
    enter = evaluate_operator_action("press_key", description="enter", window="Discord")
    assert enter.allowed and not enter.needs_confirmation
    assert evaluate_operator_action("press_key", description="alt+f4", window="Word").needs_confirmation
    assert not evaluate_operator_action("press_key", description="win+r", window="Word").allowed


def test_close_app_requires_confirmation():
    plan = parse_plan('{"action":"close_app","args":{"name":"Word"}}')
    assert plan["action"] == "close_app"
    decision = evaluate_operator_action("close_app")
    assert decision.allowed and decision.needs_confirmation
    assert not evaluate_operator_action("close_app", mode="recommend").allowed


def test_discord_toggle_mic_clicks_icon_and_verifies_by_pixels(monkeypatch, tmp_path):
    from PIL import Image, ImageDraw

    cfg = _config("deepseek")
    calls = {"locate": 0, "click": 0}
    before_img = tmp_path / "before.png"
    after_img = tmp_path / "after.png"
    im = Image.new("RGB", (64, 64), (95, 95, 95))
    im.save(before_img)
    im2 = im.copy()
    ImageDraw.Draw(im2).rectangle((22, 22, 42, 42), fill=(230, 60, 60))
    im2.save(after_img)

    class FakeCV:
        def __init__(self, *a, **k):
            pass

        async def locate(self, description, window=""):
            calls["locate"] += 1
            return {
                "found": True, "x": 32, "y": 32, "label": "mic", "window": "Discord",
                "hwnd": 0, "left": 0, "top": 0, "width": 64, "height": 64, "shot": str(before_img),
            }

        async def click_located(self, located, **k):
            calls["click"] += 1
            return {"found": True, "after_shot": str(after_img)}

    monkeypatch.setattr("dekstor_v2.operator.agent.CloudVision", FakeCV)
    op = V3Operator(config_provider=lambda: cfg, deepseek=object(), ollama=None)

    async def scenario():
        ok, message, details, label = await op._execute("discord_toggle_mic", {"state": "off"})
        assert ok and label == "discord.toggle_mic.vision"
        assert details["verification"] == "icon_pixels_after_click"
        assert details["muted"] is True and details["before_muted"] is False
        assert calls == {"locate": 1, "click": 1}
        assert "проверено по иконке" in message

    asyncio.run(scenario())


def test_sequence_plan_validation():
    plan = parse_plan(
        '{"action":"sequence","args":{"steps":['
        '{"action":"open_app","args":{"name":"Word"}},'
        '{"action":"press_key","args":{"key":"ctrl+n","window":"Word"}},'
        '{"action":"type_text","args":{"text":"привет","window":"Word"}}]}}'
    )
    assert plan["action"] == "sequence" and len(plan["args"]["steps"]) == 3
    for bad in (
        '{"action":"sequence","args":{"steps":[]}}',
        '{"action":"sequence","args":{"steps":[{"action":"shutdown"}]}}',
        '{"action":"sequence","args":{"steps":[{"action":"sequence","args":{"steps":[]}}]}}',
    ):
        try:
            parse_plan(bad)
        except PlanError:
            pass
        else:
            raise AssertionError(f"PlanError expected for {bad}")


def test_sequence_executes_steps_in_order():
    cfg = _config("deepseek")

    class FakeDeepSeek:
        async def complete(self, *a, **k):
            return (
                '{"action":"sequence","args":{"steps":['
                '{"action":"open_app","args":{"name":"Word"}},'
                '{"action":"press_key","args":{"key":"ctrl+n","window":"Word"}},'
                '{"action":"type_text","args":{"text":"привет","window":"Word"}}]}}'
            )

    async def scenario():
        op = V3Operator(config_provider=lambda: cfg, deepseek=FakeDeepSeek(), ollama=None)
        seen = []

        async def fake_execute(action, args, *, confirm=None):
            seen.append(action)
            return True, f"ok:{action}", {}, f"step.{action}"

        op._execute = fake_execute
        result = await op.run("открой Word, создай документ и напиши привет")
        assert result.success and seen == ["open_app", "press_key", "type_text"]
        assert "ok:type_text" in result.message
        assert result.steps == ["plan:sequence", "step.open_app", "step.press_key", "step.type_text"]

    asyncio.run(scenario())


def test_planner_fallback_reference_phrases():
    case = fallback_plan("Декстер, найди в поиске доктор дум lordfilm и открой первый сайт")
    assert case == {"action": "web_search_open_first", "args": {"query": "доктор дум lordfilm"}}
    search = fallback_plan("найди в поиске доктор дум lordfilm")
    assert search == {"action": "browser_search", "args": {"query": "доктор дум lordfilm"}}
    third = fallback_plan("открой третью ссылку")
    assert third == {"action": "browser_open_result", "args": {"index": 3}}
    mic = fallback_plan("выключи микрофон в дискорде")
    assert mic == {"action": "discord_toggle_mic", "args": {"state": "off"}}
    tanks = fallback_plan("запусти танки и нажми кнопку играть")
    assert tanks == {"action": "tanks_launch_play", "args": {}}
    yt = fallback_plan("включи первое видео")
    assert yt == {"action": "youtube_first_video", "args": {}}
    assert fallback_plan("выключи компьютер") is None


def test_parse_plan_requires_json_and_known_action():
    assert parse_plan('```json\n{"action":"clarify","args":{"question":"Что открыть?"}}\n```')["action"] == "clarify"
    for raw in ("это не JSON", '{"action":"shutdown"}', '{"action":"unknown"}', ""):
        try:
            parse_plan(raw)
        except PlanError:
            pass
        else:
            raise AssertionError(f"PlanError expected for {raw!r}")
    messages = build_planner_messages("цель", context="окно")
    assert "web_search_open_first" in messages[0]["content"]


def test_router_keeps_fast_universal_and_sends_tasks_to_operator():
    for text in (
        "найди в поиске доктор дум lordfilm и открой первый сайт",
        "найди в поиске доктор дум lordfilm",
        "открой третью ссылку",
        "выключи микрофон",
        "запусти танки и нажми кнопку играть",
        "включи первое видео",
    ):
        assert operator_hint(text), text
        assert should_use_operator(text, Intent("search")), text

    for text, intent in (
        ("который час", Intent("time")),
        ("открой YouTube", Intent("site")),
        ("открой калькулятор", Intent("run_app")),
        ("увеличь громкость", Intent("system")),
        ("закрой окно", Intent("automation")),
        ("включи музыку", Intent("app_action")),
    ):
        assert not operator_hint(text), text
        assert not should_use_operator(text, intent), text
    assert should_use_operator("сделай что-нибудь непонятное", None)
    # V3: generic click/type go to the operator; window management stays fast.
    assert should_use_operator("нажми на плитку новый документ", Intent("automation", {"action": "click", "name": "плитку новый документ"}))
    assert should_use_operator("введи текст привет", Intent("automation", {"action": "type"}))
    assert should_use_operator("нажми на кнопку играть", Intent("automation", {"action": "click", "name": "играть"}))
    assert not should_use_operator("закрой окно", Intent("automation", {"action": "click", "name": "закрыть окно"}))
    assert not should_use_operator("прочитай окно", Intent("automation", {"action": "read"}))


def test_v3_operator_deepseek_only_never_calls_local():
    cfg = _config("deepseek")
    calls = {"deepseek": 0, "ollama": 0}

    class FakeDeepSeek:
        async def complete(self, messages, *, model=None, max_tokens=600):
            calls["deepseek"] += 1
            return '{"action":"chat","args":{"answer":"Ответ DeepSeek"}}'

    class FakeOllama:
        async def complete(self, *a, **k):
            calls["ollama"] += 1
            raise AssertionError("Ollama must not be called in DeepSeek-only mode")

    async def scenario():
        op = V3Operator(config_provider=lambda: cfg, deepseek=FakeDeepSeek(), ollama=FakeOllama())
        result = await op.run("привет")
        assert result.success and result.message == "Ответ DeepSeek"
        assert result.planner == "v3:deepseek"
        assert calls == {"deepseek": 1, "ollama": 0}

    asyncio.run(scenario())


def test_v3_operator_local_only_never_calls_deepseek():
    cfg = _config("local")
    calls = {"deepseek": 0, "ollama": 0}

    class FakeDeepSeek:
        async def complete(self, *a, **k):
            calls["deepseek"] += 1
            raise AssertionError("DeepSeek must not be called in Local-only mode")

    class FakeOllama:
        async def complete(self, messages, *, model=None, max_tokens=500):
            calls["ollama"] += 1
            return '{"action":"clarify","args":{"question":"Уточните запрос"}}'

    async def scenario():
        op = V3Operator(config_provider=lambda: cfg, deepseek=FakeDeepSeek(), ollama=FakeOllama())
        result = await op.run("что-то")
        assert result.success and result.message == "Уточните запрос"
        assert result.planner == "v3:ollama"
        assert calls == {"deepseek": 0, "ollama": 1}

    asyncio.run(scenario())


def test_v3_operator_no_cross_provider_fallback_when_unavailable():
    cfg = _config("deepseek")
    calls = {"ollama": 0}

    class BrokenDeepSeek:
        async def complete(self, *a, **k):
            raise RuntimeError("DeepSeek недоступен")

    class FakeOllama:
        async def complete(self, *a, **k):
            calls["ollama"] += 1
            return '{"action":"chat","args":{"answer":"локальный ответ"}}'

    async def scenario():
        op = V3Operator(config_provider=lambda: cfg, deepseek=BrokenDeepSeek(), ollama=FakeOllama())
        result = await op.run("привет")
        assert not result.success
        assert "DeepSeek недоступен" in result.message
        assert calls["ollama"] == 0

    asyncio.run(scenario())


def test_v3_operator_invalid_plan_uses_deterministic_skill_without_other_ai():
    cfg = _config("deepseek")

    class BadPlanDeepSeek:
        async def complete(self, *a, **k):
            return "это не JSON"

    class FakeOllama:
        async def complete(self, *a, **k):
            raise AssertionError("no local fallback")

    async def scenario():
        op = V3Operator(config_provider=lambda: cfg, deepseek=BadPlanDeepSeek(), ollama=FakeOllama())
        plan, planner, fallback = await op._plan_with_provider("выключи микрофон в дискорде")
        assert fallback is True
        assert plan["action"] == "discord_toggle_mic"
        assert plan["args"]["state"] == "off"
        assert planner == "v3:deepseek:fallback"

    asyncio.run(scenario())


def test_v3_operator_recommendation_mode_does_not_execute():
    cfg = _config("deepseek", mode="recommend")

    class FakeDeepSeek:
        async def complete(self, *a, **k):
            return '{"action":"web_search_open_first","args":{"query":"доктор дум"}}'

    async def scenario():
        op = V3Operator(config_provider=lambda: cfg, deepseek=FakeDeepSeek(), ollama=None)

        async def boom(*a, **k):
            raise AssertionError("skill must not execute in recommendation mode")

        op._execute = boom
        result = await op.run("найди доктор дум")
        assert result.success
        assert "Рекомендация" in result.message
        assert "browser.search_open_first" not in result.steps

    asyncio.run(scenario())


def test_maybe_run_v3_operator_handles_details_with_message_key():
    """Regression: Discord/Tanks skill details include a 'message' key."""
    from types import SimpleNamespace

    from dekstor_v2.core.models import RouteKind
    from dekstor_v2.operator.agent import OperatorResult
    from dekstor_v2.ui.controller import AppController

    presented = []
    traces = []

    class FakeOperator:
        async def run(self, *a, **k):
            return OperatorResult(
                success=True,
                message="Discord: выключил микрофон",
                details={"message": "Discord: выключил микрофон", "window": "Discord"},
                steps=["plan:discord_toggle_mic", "discord.toggle_mic"],
                planner="v3:deepseek",
                action="discord_toggle_mic",
            )

    async def confirm(title, text):
        return True

    fake = SimpleNamespace(
        config=SimpleNamespace(
            operator=SimpleNamespace(enabled=True),
            voice=SimpleNamespace(wake_words=[]),
        ),
        v3_operator=FakeOperator(),
        _should_use_v3_operator=lambda text: True,
        _confirm_async=confirm,
        _append_trace=lambda trace: traces.append(trace),
        _present_result=lambda route, to_chat=True: presented.append(route),
    )

    async def scenario():
        handled = await AppController._maybe_run_v3_operator(fake, "выключи микрофон", "voice_command", "")
        assert handled
        assert presented and presented[0].kind == RouteKind.BUILTIN
        assert presented[0].result is not None and presented[0].result.success
        assert presented[0].result.data["details"]["window"] == "Discord"
        assert traces and traces[0].success

    asyncio.run(scenario())


def test_office_start_screen_detection_and_new_document_intent():
    cfg = _config("deepseek")
    op = V3Operator(config_provider=lambda: cfg, deepseek=object(), ollama=None)
    op._goal = "открой Word, создай новый документ и напиши «Dekstor V3 тест»"
    assert op._wants_new_document()
    assert op._is_office_start("word", "Microsoft Word")
    assert op._is_office_start("word", "Word")
    assert not op._is_office_start("word", "Документ1 - Word")
    assert op._is_office_start("excel", "Открытие - Microsoft Excel")
    op._goal = "открой Word"
    assert not op._wants_new_document()


def test_local_vision_click_never_calls_cloud(monkeypatch):
    cfg = _config("local")
    called = {"cloud": 0}

    class FakeVision:
        async def click(self, description, window="", confirm=None):
            return "Нажал локально."

    class BoomCloud:
        def __init__(self, *a, **k):
            called["cloud"] += 1
            raise AssertionError("DeepSeek cloud vision must not be called in local mode")

    monkeypatch.setattr("dekstor_v2.operator.agent.CloudVision", BoomCloud)
    op = V3Operator(config_provider=lambda: cfg, deepseek=object(), ollama=object(), vision=FakeVision())

    async def scenario():
        ok, message, details, label = await op._execute(
            "vision_click", {"description": "кнопка ОК", "window": "Word"}
        )
        assert ok and called["cloud"] == 0
        assert label == "vision.local_click"
        assert details["verification"] == "local_vision_click"

    asyncio.run(scenario())


def test_skydive_prefix_guidance_and_router():
    from dekstor_v2.operator.skydive import is_guidance_task, strip_agent_task

    assert strip_agent_task("агент открой настройки и включи тёмную тему") == "открой настройки и включи тёмную тему"
    assert strip_agent_task("!скайдайв: покажи, где кнопка сохранить") == "покажи, где кнопка сохранить"
    assert strip_agent_task("skydive сделай скриншот") == "сделай скриншот"
    assert strip_agent_task("открой Word") is None
    assert is_guidance_task("где включить тёмную тему?")
    assert is_guidance_task("покажи кнопку сохранить")
    assert not is_guidance_task("открой настройки и включи тёмную тему")
    assert should_use_operator("агент открой настройки", Intent("run_app"))
    assert should_use_operator("скайдайв покажи кнопку", Intent("none"))


def test_skydive_loop_click_then_done(monkeypatch):
    from types import SimpleNamespace

    import dekstor_v2.operator.skydive as sk

    cfg = _config("deepseek")
    responses = iter(
        [
            '{"action":"click","x":100,"y":200,"description":"кнопка ОК"}',
            '{"action":"done","summary":"Готово: нажал ОК."}',
        ]
    )
    calls = {"click": 0}

    class FakeDeepSeek:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "screenshot"}], [])

        async def complete(self, messages, **kwargs):
            return next(responses)

    shot = SimpleNamespace(path="shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "send_click", lambda x, y, **k: calls.__setitem__("click", calls["click"] + 1))
    monkeypatch.setattr(sk, "cursor_pos", lambda: (100, 200))
    monkeypatch.setattr(sk, "active_window_title", lambda: "Word")
    op = V3Operator(config_provider=lambda: cfg, deepseek=FakeDeepSeek(), ollama=None)

    async def scenario():
        data = await sk.SkydiveAgent(FakeDeepSeek(), show_overlay=False).run("нажми ОК в Word")
        assert data["success"] is True
        assert "нажал ОК" in data["message"]
        assert data["steps"] == ["agent:click", "agent:done"]
        assert calls["click"] == 1
        assert data["details"]["steps"] == 2

    asyncio.run(scenario())


def test_skydive_chat_typing_and_send_are_allowed_without_confirmation():
    import dekstor_v2.operator.skydive as sk

    cfg = _config("deepseek")
    agent = sk.SkydiveAgent(deepseek=object(), show_overlay=False)
    asked = []

    async def confirm(title, text):
        asked.append((title, text))
        return True

    async def scenario():
        ok, why = await agent._authorize(
            "type", {"text": "привет"}, "Discord", confirm, None
        )
        assert ok and why == ""
        assert not asked
        ok2, why2 = await agent._authorize(
            "key", {"keys": "enter"}, "Discord", confirm, None
        )
        assert ok2 and not asked
        bad, why3 = await agent._authorize(
            "key", {"keys": "win+r"}, "Word", confirm, None
        )
        assert not bad and "запрещ" in why3.casefold() or "недоступ" in why3.casefold() or why3

    asyncio.run(scenario())


def test_agent_mode_local_uses_ollama_adapter_without_deepseek(monkeypatch):
    from dekstor_v2.operator.skydive import SkydiveAgent

    cfg = _config("local")

    class BoomDeepSeek:
        async def complete(self, *a, **k):
            raise AssertionError("Agent local mode must not call DeepSeek")

        async def attachment_blocks(self, *a, **k):
            raise AssertionError("Agent local mode must not call DeepSeek")

    class FakeOllama:
        def __init__(self):
            self.calls = []

        async def image_blocks(self, paths):
            self.calls.append(("image_blocks", list(paths)))
            return (["ZmFrZQ=="], ["shot"])

        async def complete(self, messages, **kwargs):
            self.calls.append(("complete", kwargs))
            return '{"action":"done","summary":"локально готово"}'

    fake = FakeOllama()
    seen = {}

    async def fake_run(self, goal, **kwargs):
        seen["llm"] = type(self.deepseek).__name__
        blocks, _ = await self.deepseek.attachment_blocks(["screen.png"])
        raw = await self.deepseek.complete(
            [{"role": "user", "content": blocks}], model="deepseek-flash",
            max_tokens=900, response_format={"type": "json_object"},
        )
        assert "image_url" in str(blocks)
        assert "локально" in raw
        return {"success": True, "message": "локально ок", "steps": ["agent:done"],
                "planner": "v3:skydive", "details": {}}

    monkeypatch.setattr(SkydiveAgent, "run", fake_run)
    op = V3Operator(config_provider=lambda: cfg, deepseek=BoomDeepSeek(), ollama=fake)
    res = asyncio.run(op.run_agent("открой настройки"))
    assert res.success is True and "локально" in res.message
    assert seen["llm"] == "OllamaSkydiveAdapter"
    assert any(name == "image_blocks" for name, _ in fake.calls)
    assert any(name == "complete" for name, _ in fake.calls)


def test_skydive_custom_instructions_reach_planner_and_speed(monkeypatch):
    from types import SimpleNamespace

    import dekstor_v2.operator.skydive as sk

    captured: dict[str, str] = {}

    class FakeDeepSeek:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            captured["text"] = str(messages)
            return '{"action":"done","summary":"ок"}'

    shot = SimpleNamespace(path="shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Блокнот")
    agent = sk.SkydiveAgent(
        FakeDeepSeek(),
        show_overlay=False,
        action_speed="fast",
        custom_instructions="используй Блокнот, а не Word",
    )
    data = asyncio.run(agent.run("напиши привет"))
    assert data["success"] is True
    assert "используй Блокнот, а не Word" in captured["text"]
    assert abs(agent._pace(1.0) - 0.5) < 0.001


def test_agent_is_default_engine_and_base_prefix_bypasses_it(monkeypatch):
    cfg = _config("deepseek")
    cfg.operator.agent_default = True
    called = {"agent": [], "base": 0}
    op = V3Operator(config_provider=lambda: cfg, deepseek=object(), ollama=None)

    async def fake_agent(goal, **kwargs):
        from dekstor_v2.operator.agent import OperatorResult

        called["agent"].append(goal)
        return OperatorResult(success=True, message="agent:" + goal)

    async def fake_plan(goal, **kwargs):
        called["base"] += 1
        return {"action": "chat", "args": {"answer": "base"}}, "v3:deepseek", False

    monkeypatch.setattr(op, "run_agent", fake_agent)
    monkeypatch.setattr(op, "_plan_with_provider", fake_plan)

    async def scenario():
        r1 = await op.run("открой Word")
        assert r1.success and called["agent"] == ["открой Word"]
        r2 = await op.run("привет")
        assert r2.success and called["base"] >= 1
        r3 = await op.run("навыки открой Word")
        assert r3.success and called["base"] >= 2
        assert called["agent"] == ["открой Word"]

    asyncio.run(scenario())


def test_agent_tool_executor_runs_open_app(monkeypatch):
    from types import SimpleNamespace

    import dekstor_v2.operator.skydive as sk

    cfg = _config("deepseek")
    cfg.operator.agent_default = True
    seen = []

    class FakeDS:
        calls = 0

        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            FakeDS.calls += 1
            if FakeDS.calls == 1:
                return '{"action":"tool","name":"open_app","args":{"name":"Word"},"description":"открыть Word"}'
            return '{"action":"done","summary":"ok"}'

    op = V3Operator(config_provider=lambda: cfg, deepseek=FakeDS(), ollama=None)

    async def fake_execute(name, args, **kwargs):
        seen.append((name, args))
        return True, "Открыл Word", {}, "app.open"

    monkeypatch.setattr(op, "_execute", fake_execute)
    shot = SimpleNamespace(path="shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Word")

    async def scenario():
        res = await op.run_agent("открой Word")
        assert res.success
        assert seen and seen[0][0] == "open_app" and seen[0][1]["name"] == "Word"
        assert "agent:tool" in res.steps

    asyncio.run(scenario())


def test_skydive_step_limit_is_not_reported_as_success(monkeypatch):
    from types import SimpleNamespace

    import dekstor_v2.operator.skydive as sk

    class FakeDS:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            return '{"action":"click","x":10,"y":20,"description":"куда-то"}'

    shot = SimpleNamespace(path="shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "send_click", lambda *a, **k: None)
    monkeypatch.setattr(sk, "cursor_pos", lambda: (10, 20))
    monkeypatch.setattr(sk, "active_window_title", lambda: "Word")
    agent = sk.SkydiveAgent(FakeDS(), show_overlay=False, max_steps=2)
    data = asyncio.run(agent.run("щёлкни"))
    assert data["success"] is False
    assert "лимит" in data["message"].casefold()
    assert data["steps"] == ["agent:click", "agent:click"]


def test_agent_never_executes_in_recommend_mode(monkeypatch):
    cfg = _config("deepseek", mode="recommend")
    cfg.operator.agent_default = True
    called = {"agent": 0, "base": 0}
    op = V3Operator(config_provider=lambda: cfg, deepseek=object(), ollama=None)

    async def fake_agent(goal, **kwargs):
        called["agent"] += 1
        raise AssertionError("Agent must not run in recommend mode")

    async def fake_plan(goal, **kwargs):
        called["base"] += 1
        return {"action": "chat", "args": {"answer": "совет"}}, "v3:deepseek", False

    orig_run_agent = op.run_agent
    monkeypatch.setattr(op, "run_agent", fake_agent)
    monkeypatch.setattr(op, "_plan_with_provider", fake_plan)

    async def scenario():
        r = await op.run("открой Word")
        assert r.success and called["agent"] == 0 and called["base"] == 1
        r2 = await orig_run_agent("открой Word")
        assert r2.success is False and r2.steps == ["agent:recommend_mode"]

    asyncio.run(scenario())


def test_skydive_draw_and_guidance_are_terminal_success(monkeypatch):
    from types import SimpleNamespace

    import dekstor_v2.operator.skydive as sk

    class FakeDS:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            return '{"action":"draw","points":[[100,100],[200,150],[300,100]],"note":"Стрелка"}' 

    shot = SimpleNamespace(path="shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Word")
    data = asyncio.run(sk.SkydiveAgent(FakeDS(), show_overlay=False).run("покажи стрелкой"))
    assert data["success"] is True
    assert data["steps"] == ["agent:draw"]
    assert "Стрелка" in data["message"]


def test_skydive_tool_args_normalization_for_open_app_and_browser():
    import dekstor_v2.operator.skydive as sk

    a = sk.SkydiveAgent._normalize_tool_args("open_app", {"app": "Word"}, {"description": "Открыть Word"}, "Word")
    assert a["name"] == "Word"
    b = sk.SkydiveAgent._normalize_tool_args("open_app", {}, {"description": "Открыть Microsoft Word"}, "")
    assert b["name"] == "word"
    c = sk.SkydiveAgent._normalize_tool_args("browser_search", {"q": "погода"}, {}, "")
    assert c["query"] == "погода"
    d = sk.SkydiveAgent._normalize_tool_args("discord_toggle_mic", {}, {"description": "выключить микрофон"}, "Discord")
    assert d["state"] == "off"
    e = sk.SkydiveAgent._normalize_tool_args("type_text", {}, {"description": "написать", "text": "привет"}, "Word")
    assert e["text"] == "привет" and e["window"] == "Word"


def test_desktop_input_key_mapping_latin_under_russian_layout():
    from dekstor_v2.operator.desktop_input import _vk_for

    assert _vk_for("n") == 0x4E
    assert _vk_for("v") == 0x56
    assert _vk_for("a") == 0x41
    assert _vk_for("5") == 0x35
    assert _vk_for("enter") == 0x0D


def test_parse_json_object_salvages_first_complete_object():
    from dekstor_v2.operator.vision import _parse_json_object

    a = _parse_json_object('{"action":"click","x":1,"y":2}\n\nuser{"action":"done"}')
    assert a["action"] == "click"
    b = _parse_json_object('{"action":"tool","name":"open_app","args":{"name":"Word"}}|}')
    assert b["name"] == "open_app"


def test_activity_toast_hidden_for_plain_ai_answers():
    from types import SimpleNamespace

    from dekstor_v2.ui.controller import should_show_activity

    guidance = SimpleNamespace(
        result=SimpleNamespace(
            message="Квантовая физика — большой ответ…",
            data={"details": {"guidance": True}},
        )
    )
    long_answer = SimpleNamespace(
        result=SimpleNamespace(message="x" * 500, data={"details": {}})
    )
    action = SimpleNamespace(
        result=SimpleNamespace(message="Открыл Word и ввёл текст.", data={"details": {"guidance": False}})
    )
    assert not should_show_activity(guidance)
    assert not should_show_activity(long_answer)
    assert should_show_activity(action)


def test_general_questions_go_to_fast_ai_chat_not_agent():
    from dekstor_v2.ui.controller import is_general_ai_question

    for text in (
        "что такое квантовая физика",
        "как дела?",
        "расскажи про космос",
        "почему небо синее",
        "напиши стих про зиму",
        "объясни, что такое фотон",
    ):
        assert is_general_ai_question(text), text
    for text in (
        "открой word создай новый документ и напиши дима",
        "открой мир танков и нажми играть",
        "выключи микрофон в дискорде",
        "покажи, где кнопка Сохранить",
        "можешь открыть Word?",
        "Агент: расскажи про космос",
        "!что такое квантовая физика",
        "что такое Word?",
        "напиши в открытом чате Dekstor V2 сообщение: проверка связи",
        "напиши сообщение другу в дискорде",
    ):
        assert not is_general_ai_question(text), text


def test_desktop_dir_is_real_shell_desktop():
    from dekstor_v2.operator.agent import _desktop_dir

    desk = _desktop_dir()
    assert desk.name.casefold() == "desktop"
    assert desk.is_dir()


def test_browser_followup_routing_helpers():
    from dekstor_v2.operator.agent import _open_result_index, _wants_youtube_first_video

    assert _open_result_index("открой теперь первую ссылку") == 1
    assert _open_result_index("открой третью ссылку в выдаче") == 3
    assert _open_result_index("нажми 2-й результат") == 2
    assert _open_result_index("открой сайт example.com") is None
    assert _wants_youtube_first_video("открой браузер гугл хром зайди в ютуб и открой 1 видио")
    assert _wants_youtube_first_video("включи первое видео на YouTube")
    assert not _wants_youtube_first_video("открой YouTube")


def test_wait_for_window_tool_keeps_nonexistent_title():
    from dekstor_v2.operator.skydive import SkydiveAgent

    agent = SkydiveAgent(None, max_steps=12, max_seconds=180)
    out = agent._normalize_tool_args(
        "wait_for_window",
        {"window": "Мир танков", "timeout": 120},
        {"description": "дождаться окна игры"},
        "Dekstor V3 Test",
    )
    assert out["window"] == "Мир танков"
    assert out["timeout"] == 120
    assert evaluate_operator_action("wait_for_window").allowed


def test_file_tools_policy_and_paths():
    from pathlib import Path

    from dekstor_v2.operator.agent import OperatorVisionError, _safe_user_path

    decision = evaluate_operator_action("file_delete", description="удалить файл")
    assert decision.allowed and decision.needs_confirmation
    assert evaluate_operator_action("file_copy").allowed
    assert not evaluate_operator_action("file_copy").needs_confirmation
    assert _safe_user_path(str(Path.home() / "Downloads" / "x.txt")).name == "x.txt"
    for blocked in (
        r"C:\Windows\win.ini",
        str(Path.home() / "AppData" / "Local" / "x.txt"),
        r"C:\Users\PC\Documents\deepseek-harness\default-workspace\x.txt",
    ):
        try:
            _safe_user_path(blocked)
        except OperatorVisionError:
            pass
        else:
            raise AssertionError(f"path should be blocked: {blocked}")


def test_prompt_injection_floor_cards_and_progress_diff(tmp_path):
    from PIL import Image, ImageDraw

    from dekstor_v2.operator.skydive import _shots_significantly_different

    card = evaluate_operator_action("type_text", description="4111 1111 1111 1111")
    assert not card.allowed
    key = evaluate_operator_action("type_text", description="-----BEGIN PRIVATE KEY-----\nabc")
    assert not key.allowed
    assert evaluate_operator_action("type_text", description="привет, это обычный текст").allowed

    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    c = tmp_path / "c.png"
    img = Image.new("RGB", (640, 360), "white")
    img.save(a)
    img.save(b)
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 100, 500, 300], fill="black")
    img.save(c)
    assert not _shots_significantly_different(str(a), str(b))
    assert _shots_significantly_different(str(a), str(c))


def test_instant_command_matching():
    from dekstor_v2.operator.instant import match_instant

    scroll = match_instant("прокрути вниз")
    assert scroll and scroll.kind == "scroll" and scroll.args["delta"] < 0
    assert match_instant("прокрути вверх на 3").args["delta"] == 3
    assert match_instant("открой Steam").kind == "open_app"
    assert match_instant("открой Steam").args["name"] == "Steam"
    assert match_instant("открой сайт example.com").args["url"] == "https://example.com"
    yandex = match_instant("найди в яндексе доктор дум")
    assert yandex and yandex.kind == "browser_search"
    assert yandex.args["engine"] == "yandex" and yandex.args["query"] == "доктор дум"
    assert match_instant("найди в поиске доктор дум").args["engine"] == "google"
    assert match_instant("нажми ctrl+s").args["key"] == "ctrl+s"
    assert match_instant("следующая вкладка").args["key"] == "ctrl+tab"
    assert match_instant("открой word создай новый документ") is None
    assert match_instant("открой мир танков и нажми играть") is None
    assert match_instant("Агент: открой Steam") is None
    uia = match_instant("нажми кнопку Test UIA в окне UIA Probe Window")
    assert uia and uia.kind == "uia_click"
    assert uia.args == {"name": "Test UIA", "window": "UIA Probe Window"}
    uia2 = match_instant("нажми на файл Alpha.txt в окне V3UiaTest")
    assert uia2 and uia2.kind == "uia_click"
    assert uia2.args["name"] == "Alpha.txt" and uia2.args["window"] == "V3UiaTest"
    assert match_instant("открой Steam и нажми кнопку Играть в окне Steam") is None


def test_uia_layer_policy_matching_and_prompt():
    from dekstor_v2.operator.skydive import SkydiveAgent, _SYSTEM_PROMPT
    from dekstor_v2.operator.uia import UIAError, format_snapshot, select_element

    assert evaluate_operator_action("uia_click", description="Сохранить").allowed
    denied = evaluate_operator_action("uia_click", description="Удалить файл")
    assert not denied.allowed
    assert not evaluate_operator_action("uia_click", description="Оплатить заказ").allowed
    assert evaluate_operator_action("uia_click", description="Выключить микрофон").allowed

    snap = {
        "window": "Документ1 - Word",
        "elements": [
            {"idx": 1, "name": "Сохранить", "role": "button", "x": 10, "y": 20},
            {"idx": 2, "name": "Сохранить как", "role": "button", "x": 30, "y": 20},
            {"idx": 3, "name": "Поиск", "role": "edit", "x": 50, "y": 20},
        ],
        "truncated": False,
    }
    assert select_element(snap, "Сохранить")["x"] == 10
    assert select_element(snap, "Поиск", role="edit")["x"] == 50
    assert select_element(snap, "сохран")["idx"] == 1
    try:
        select_element(snap, "Печать")
    except UIAError:
        pass
    else:
        raise AssertionError("missing UIA element should raise")
    text = format_snapshot(snap)
    assert "button «Сохранить»" in text and "edit «Поиск»" in text
    ranked = format_snapshot(snap, limit=3, task="нажми Сохранить")
    assert ranked.index("«Сохранить»") < ranked.index("«Поиск»")

    agent = SkydiveAgent(None, max_steps=12, max_seconds=180)
    out = agent._normalize_tool_args(
        "uia_click", {"name": "Библиотека"}, {"description": "Открыть библиотеку Steam"}, "Steam"
    )
    assert out["name"] == "Библиотека"
    assert out["window"] == "Steam"
    prompt = _SYSTEM_PROMPT.format(
        task="нажми Сохранить", target="Word", width=1920, height=1080, active="Документ1 - Word",
        history="", extra="", custom="", elements=text,
    )
    assert "Элементы UI Automation" in prompt and "Сохранить" in prompt


def test_focus_guard_and_click_signature():
    from dekstor_v2.operator.skydive import _click_signature, _focus_allows_input

    assert _focus_allows_input("type", "", "Документ1 - Word", "Документ1 - Word")
    assert not _focus_allows_input("type", "", "Документ1 - Word", "Другое окно")
    assert not _focus_allows_input("type", "", "Документ1 - Word", "Dekstor V3 Test")
    assert not _focus_allows_input("key", "enter", "Документ1 - Word", "Dekstor V3 Test")
    assert _focus_allows_input("key", "alt+tab", "Документ1 - Word", "Декущий другое")
    assert _focus_allows_input("key", "win", "x", "Dekstor V3 Test")
    assert _focus_allows_input("click", "", "x", "Dekstor V3 Test")
    a = _click_signature("click", {"x": 100, "y": 200, "button": "left"})
    b = _click_signature("click", {"x": 101, "y": 199, "button": "left"})
    assert a == b and a
    assert a != _click_signature("click", {"x": 300, "y": 400})
    assert _click_signature("tool", {}, "uia_click", {"name": "Сохранить", "window": "Word"}) == \
        _click_signature("tool", {}, "uia_click", {"name": "сохранить", "window": "word"})


def test_preview_modes_and_private_capture(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from dekstor_v2.operator import skydive as sk
    from dekstor_v2.settings.config import OperatorConfig

    assert OperatorConfig(mode="dry_run", private_capture=True).private_capture
    assert set(OperatorConfig.model_fields["mode"].annotation.__args__) == {
        "manage", "recommend", "dry_run", "guide"
    }
    assert not evaluate_operator_action("vision_click", mode="dry_run", description="Сохранить").allowed
    assert not evaluate_operator_action("press_key", mode="guide", description="ctrl+s").allowed

    class FakeDeepSeek:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            return '{"action":"click","x":100,"y":200,"description":"кнопка"}'

    shot = SimpleNamespace(path="fake-shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Блокнот")
    called = {"click": 0}
    monkeypatch.setattr(sk, "send_click", lambda *a, **k: called.__setitem__("click", called["click"] + 1))
    monkeypatch.setattr(sk, "cursor_pos", lambda: (0, 0))

    dry = sk.SkydiveAgent(FakeDeepSeek(), show_overlay=False, dry_run=True)
    data = asyncio.run(dry.run("нажми кнопку"))
    assert data["success"] is True
    assert "dry-run" in data["message"].casefold() and "не выполнено" in data["message"].casefold()
    assert "dry_run:preview" in data["steps"] and called["click"] == 0

    guide = sk.SkydiveAgent(FakeDeepSeek(), show_overlay=False, guide_only=True)
    data2 = asyncio.run(guide.run("покажи кнопку"))
    assert data2["success"] is True and "guide" in data2["message"].casefold()
    assert "guide:preview" in data2["steps"] and called["click"] == 0

    class DoneDeepSeek(FakeDeepSeek):
        async def complete(self, messages, **kwargs):
            return '{"action":"done","summary":"ок"}'

    private_shot = SimpleNamespace(path="private-shot.png", width=800, height=600, left=10, top=20)
    seen = {}
    def fake_capture_window(title):
        seen["window"] = title
        return private_shot
    import dekstor_v2.operator.vision as op_vision
    monkeypatch.setattr(op_vision, "capture_window", fake_capture_window)
    def no_full(**k):
        raise AssertionError("full-screen capture must not be used in private mode")
    monkeypatch.setattr(sk, "capture_full_screen", no_full)
    private = sk.SkydiveAgent(DoneDeepSeek(), show_overlay=False, private_capture=True)
    data3 = asyncio.run(private.run("проверь"))
    assert data3["success"] is True and seen.get("window") == "Блокнот"
    # CUA/foreground may be Dekstor's own chat; private mode must fall back to
    # the target window captured when the user issued the command, not fail or
    # capture the whole screen.
    seen.clear()
    monkeypatch.setattr(sk, "active_window_title", lambda: "Dekstor V3 Test")
    data4 = asyncio.run(private.run("проверь", target="Блокнот"))
    assert data4["success"] is True and seen.get("window") == "Блокнот"


def test_confirmation_pill_defaults_and_countdown():
    from dekstor_v2.ui.controller import (
        CONFIRM_TIMEOUT_SECONDS,
        ConfirmationRequest,
        _confirmation_countdown_text,
    )

    req = ConfirmationRequest("t", "text")
    assert req.result is False and req.timed_out is False and req.request_id == ""
    assert CONFIRM_TIMEOUT_SECONDS == 30
    text = _confirmation_countdown_text("a1b2c3", 30)
    assert "Одноразовое подтверждение a1b2c3" in text and "30 с" in text
    assert "0 с" in _confirmation_countdown_text("a1b2c3", -5)


def test_jsonl_journal_replay_and_mcp_readonly(monkeypatch, tmp_path):
    import json

    from dekstor_v2.operator import journal, mcp_server

    monkeypatch.setenv("DEKSTOR_DATA_DIR", str(tmp_path))
    trace = journal.record_task_start("открой сайт example.com", source="text", target="Chrome", mode="manage")
    journal.record_task_result(
        {"success": True, "message": "готово", "planner": "v3:instant", "action": "browser_open_url",
         "latency_ms": 123, "steps": ["instant:browser_open_url"], "details": {"url": "https://example.com"}},
        trace_id=trace, source="text", text="открой сайт example.com", target="Chrome",
    )
    journal.record_confirmation("Удалить", "путь", request_id="rq1", approved=False, timed_out=True, trace_id=trace)
    files = list((tmp_path / "journal").glob("*.jsonl"))
    assert files
    lines = [json.loads(line) for line in files[0].read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in lines] == ["task_start", "task_result", "confirmation"]
    replay = journal.replay_trace(trace)
    assert replay["found"] and replay["readonly"] and replay["success"] is True
    assert replay["steps"] == ["instant:browser_open_url"]
    assert len(journal.read_recent(2)) == 2

    init = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
    })
    assert init["result"]["serverInfo"]["name"] == "dekstor-v3-journal"
    assert mcp_server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = mcp_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {tool["name"] for tool in tools["result"]["tools"]}
    assert names == {"v3_status", "v3_journal_tail", "v3_replay"}
    tail = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "v3_journal_tail", "arguments": {"limit": 5}},
    })
    payload = json.loads(tail["result"]["content"][0]["text"])
    assert payload["read_only"] is True and len(payload["events"]) >= 3
    rep = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "v3_replay", "arguments": {"trace_id": trace}},
    })
    assert json.loads(rep["result"]["content"][0]["text"])["trace_id"] == trace
    bad = mcp_server.handle_message({"jsonrpc": "2.0", "id": 5, "method": "no/such"})
    assert bad["error"]["code"] == -32601


def test_app_notes_decision_helper_and_prompt_injection(monkeypatch, tmp_path):
    import asyncio
    from types import SimpleNamespace

    from dekstor_v2.operator import appnotes, decision
    from dekstor_v2.operator import skydive as sk

    monkeypatch.setenv("DEKSTOR_DATA_DIR", str(tmp_path))
    assert appnotes.normalize_app("Документ1 - Word") == "word"
    assert appnotes.normalize_app("Password Manager") != "word"
    assert appnotes.normalize_app("Мир танков") == "tanki"
    key, note = appnotes.note_for_window("Документ1 - Word")
    assert key == "word" and "Word" in note
    appnotes.set_note("Word", "ПАМЯТКА-ТЕСТ: сначала сохрани документ.")
    assert "ПАМЯТКА-ТЕСТ" in appnotes.note_for_window("Документ1 - Word")[1]
    appnotes.set_note("Telegram", "Не отправляй сообщения без просьбы.")
    assert appnotes.note_for_window("Telegram")[0] == "telegram"
    assert appnotes.delete_note("Telegram") is True

    hints = decision.heuristic_hints(
        "нажми кнопку Сохранить", "Документ1 - Word", [{"name": "Сохранить"}],
        ["1. клик → Экран не изменился после «клик» (1/3)."],
    )
    joined = " ".join(hints)
    assert "uia_click" in joined and "не повторяй" in joined.casefold()
    hints_browser = decision.heuristic_hints("открой сайт", "Chrome", [], [])
    assert any("Браузер" in h for h in hints_browser)

    class FakeOllama:
        async def complete(self, messages, **kwargs):
            return "Проверь заголовок окна перед сохранением."

    helper = decision.DecisionHelper(FakeOllama(), model="m", enabled=True, timeout=2)
    advice = asyncio.run(helper.advise("нажми Сохранить", "Word", [{"name": "Сохранить"}], []))
    assert any("Локальная модель" in item and "Проверь заголовок" in item for item in advice)

    captured = {"text": ""}

    class FakeDeepSeek:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            captured["text"] = str(messages)
            return '{"action":"done","summary":"ок"}'

    shot = SimpleNamespace(path="fake-shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Документ1 - Word")
    agent = sk.SkydiveAgent(FakeDeepSeek(), show_overlay=False)
    data = asyncio.run(agent.run("нажми Сохранить"))
    assert data["success"] is True
    assert "ПАМЯТКА-ТЕСТ" in captured["text"]


def test_skydive_done_rejected_without_visible_change(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace

    from dekstor_v2.operator import skydive as sk

    actions = [
        {"action": "key", "keys": "enter", "description": "нажать enter"},
        {"action": "done", "summary": "готово"},
    ]

    class SeqDeepSeek:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            return json.dumps(actions.pop(0) if actions else {"action": "done", "summary": "готово"})

    shot = SimpleNamespace(path="fake-shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Блокнот")
    monkeypatch.setattr(sk, "cursor_pos", lambda: (0, 0))
    monkeypatch.setattr(sk, "send_key_combo", lambda *a, **k: None)
    monkeypatch.setattr(sk, "_shots_significantly_different", lambda a, b: False)
    agent = sk.SkydiveAgent(SeqDeepSeek(), max_steps=3, show_overlay=False, action_speed="fast")
    data = asyncio.run(agent.run("нажми enter"))
    assert data["success"] is False
    assert "agent:done_without_change" in data["steps"]


def test_progress_diff_detects_small_real_change_but_ignores_taskbar(tmp_path):
    from PIL import Image, ImageDraw

    from dekstor_v2.operator.skydive import _shots_significantly_different

    base = Image.new("RGB", (1920, 1080), (20, 20, 20))
    a = tmp_path / "a.png"
    base.save(a)
    b_img = base.copy()
    ImageDraw.Draw(b_img).rectangle((100, 100, 130, 130), fill=(240, 240, 240))
    b = tmp_path / "b.png"
    b_img.save(b)
    assert _shots_significantly_different(str(a), str(b)) is True

    c_img = base.copy()
    ImageDraw.Draw(c_img).rectangle((1700, 1040, 1900, 1075), fill=(255, 255, 255))
    c = tmp_path / "c.png"
    c_img.save(c)
    assert _shots_significantly_different(str(a), str(c)) is False
    assert _shots_significantly_different(str(a), str(a)) is False


def test_simple_click_auto_finish_and_repeat_click_limit(monkeypatch):
    import asyncio
    import json
    from types import SimpleNamespace

    from dekstor_v2.operator import skydive as sk

    assert sk._is_simple_click_task("щёлкни по кнопке Test UIA в окне UIA Probe Window")
    assert not sk._is_simple_click_task("нажми ОК и открой Word")
    assert not sk._is_simple_click_task("нажми кнопку Сохранить")
    assert not sk._is_simple_click_task("просто нажми enter")

    shot = SimpleNamespace(path="fake-shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Word")
    monkeypatch.setattr(sk, "cursor_pos", lambda: (0, 0))
    monkeypatch.setattr(sk, "send_click", lambda *a, **k: None)
    monkeypatch.setattr(sk, "_shots_significantly_different", lambda a, b: True)

    class ClickOnce:
        def __init__(self):
            self.calls = 0

        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            self.calls += 1
            if self.calls > 1:
                raise AssertionError("auto-finish should avoid a second model call")
            return '{"action":"click","x":100,"y":200,"description":"кнопка OK"}'

    llm = ClickOnce()
    data = asyncio.run(
        sk.SkydiveAgent(llm, show_overlay=False, auto_finish_click=True).run("щёлкни кнопку OK")
    )
    assert data["success"] is True and llm.calls == 1
    assert "agent:click" in data["steps"] and "agent:auto_done_after_click" in data["steps"]

    class SameTool:
        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            return json.dumps({"action": "tool", "name": "uia_click",
                               "args": {"name": "X", "window": "Word"}})

    data2 = asyncio.run(
        sk.SkydiveAgent(SameTool(), max_steps=6, show_overlay=False).run("щёлкни X в Word")
    )
    assert data2["success"] is False
    assert "agent:repeat_click_limit" in data2["steps"]


def test_stop_interrupts_wait_for_window(monkeypatch):
    import asyncio
    import json
    import time
    from types import SimpleNamespace

    from dekstor_v2.operator import skydive as sk
    import dekstor_v2.ui.agent_overlay as overlay_module

    class FakeOverlay:
        def __init__(self):
            self.stop_requested = False
            self.paused = False
            self.pause_auto = False
            self.statuses = []

        def set_status(self, text):
            self.statuses.append(text)

        def hide_for_capture(self):
            pass

        def show_after_capture(self):
            pass

        def close(self):
            pass

    overlay = FakeOverlay()
    monkeypatch.setattr(overlay_module, "create_agent_overlay", lambda task: overlay)
    shot = SimpleNamespace(path="fake-shot.png", width=1920, height=1080, left=0, top=0)
    monkeypatch.setattr(sk, "capture_full_screen", lambda **k: shot)
    monkeypatch.setattr(sk, "active_window_title", lambda: "Рабочий стол")
    monkeypatch.setattr(sk, "cursor_pos", lambda: (0, 0))

    class WaitLLM:
        def __init__(self):
            self.calls = 0

        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"action": "tool", "name": "wait_for_window",
                                   "args": {"window": "Никогда не появится", "timeout": 120}})
            return '{"action":"done","summary":"ok"}'

    async def tool_executor(name, args):
        await asyncio.sleep(30)
        return True, "window appeared"

    llm = WaitLLM()
    agent = sk.SkydiveAgent(
        llm, show_overlay=True, tool_executor=tool_executor, max_steps=4,
    )

    async def scenario():
        task = asyncio.create_task(agent.run("жди окно"))
        await asyncio.sleep(0.6)
        overlay.stop_requested = True
        started = time.monotonic()
        data = await asyncio.wait_for(task, timeout=5)
        return data, time.monotonic() - started

    data, elapsed = asyncio.run(scenario())
    assert data["success"] is False
    assert "остановлена" in data["message"].casefold()
    assert "agent:stopped" in data["steps"]
    assert elapsed < 3.0 and llm.calls == 1
