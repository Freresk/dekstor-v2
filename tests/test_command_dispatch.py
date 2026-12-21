from __future__ import annotations

import asyncio
from collections import deque
from types import MethodType, SimpleNamespace

from dekstor_v2.ui.controller import AppController


class FakeWindow:
    def __init__(self):
        self.feeds = []
        self.chat_page = SimpleNamespace(clear_upload_status=lambda: None)

    def add_feed(self, text, ok=True):
        self.feeds.append((text, ok))


class FakePlanner:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def plan_command(self, text, *, system_prompt, max_tokens=1200):
        self.calls.append((text, system_prompt))
        return self.responses.pop(0)


class FakeComputer:
    def __init__(self, fail_first=False):
        self.fail_first = fail_first
        self.calls = []

    async def execute(self, name, args, confirm):
        self.calls.append((name, dict(args)))
        if self.fail_first and len(self.calls) == 1:
            raise RuntimeError("элемент не найден")
        return f"выполнено: {name}"


def build_fake(responses, fail_first=False):
    traces = []
    presented = []
    asked = []
    window = FakeWindow()
    fake = SimpleNamespace(
        _control_tools_enabled=lambda: True,
        _ai_ready=lambda: True,
        _resolve_target_window=lambda: "Telegram",
        _operator_context=lambda target, trigger, failure="": f"target={target}; trigger={trigger}; failure={failure}",
        _append_trace=lambda trace: traces.append(trace),
        _present_operator_message=lambda text, success=True: presented.append((text, success)),
        window=window,
        ctx=SimpleNamespace(ai=FakePlanner(responses)),
        computer_control=FakeComputer(fail_first),
        _command_target_window="",
        _command_traces=deque(),
        _ai_busy=False,
        _flush_deferred_confirmations=lambda: None,
    )

    async def ask(text):
        asked.append(text)

    async def confirm(title, text):
        return True

    fake._ask_ai = ask
    fake._confirm_async = confirm
    fake._plan_for = MethodType(AppController._plan_for, fake)
    fake._execute_plan_steps = MethodType(AppController._execute_plan_steps, fake)
    fake._run_ai_command = MethodType(AppController._run_ai_command, fake)
    return fake, traces, presented, asked


def test_ai_plan_executes_and_binds_target_window():
    fake, traces, presented, asked = build_fake([
        '{"kind":"plan","summary":"Нажать Сохранить","steps":[{"tool":"click_control","args":{"name":"Сохранить"}}]}'
    ])
    handled = asyncio.run(fake._run_ai_command("нажми сохранить", "Word", trigger="execution_failed"))
    assert handled
    assert fake.computer_control.calls == [("click_control", {"name": "Сохранить", "window": "Word"})]
    assert presented and presented[-1][1] is True
    assert traces and traces[-1].planner == "ai" and traces[-1].success
    assert not asked


def test_invalid_plan_falls_back_to_free_ai_mode():
    fake, traces, presented, asked = build_fake(["не JSON"])
    handled = asyncio.run(fake._run_ai_command("сделай что-то", "Telegram"))
    assert handled
    assert asked == ["сделай что-то"]
    assert traces and "некорректный план" in traces[-1].outcome


def test_plan_clarification_does_not_run_tools():
    fake, traces, presented, asked = build_fake([
        '{"kind":"clarify","question":"В каком окне сохранить?"}'
    ])
    handled = asyncio.run(fake._run_ai_command("сохрани", "Word"))
    assert handled
    assert fake.computer_control.calls == []
    assert presented == [("В каком окне сохранить?", True)]
    assert not asked


def test_failed_first_step_replans_once():
    fake, traces, presented, asked = build_fake(
        [
            '{"kind":"plan","summary":"Нажать кнопку","steps":[{"tool":"click_control","args":{"name":"Сохранить"}}]}',
            '{"kind":"plan","summary":"Нажать кнопку другим именем","steps":[{"tool":"click_control","args":{"name":"Сохранить файл"}}]}',
        ],
        fail_first=True,
    )
    handled = asyncio.run(fake._run_ai_command("нажми сохранить", "Word"))
    assert handled
    assert len(fake.computer_control.calls) == 2
    assert "элемент не найден" in fake.ctx.ai.calls[1][1]
    assert traces and traces[-1].success
