from __future__ import annotations

import pytest

from dekstor_v2.core.command_plan import (
    PlanValidationError,
    build_planner_prompt,
    is_desktop_title,
    parse_plan,
)


def test_parse_action_plan_from_markdown():
    raw = """```json
    {"kind":"plan","confidence":0.9,"summary":"Нажать Сохранить","target_window":"Word",
     "steps":[{"tool":"click_control","args":{"name":"Сохранить"}}]}
    ```"""
    plan = parse_plan(raw)
    assert plan.kind == "plan"
    assert plan.is_actionable
    assert plan.steps[0].tool == "click_control"
    assert plan.steps[0].args["name"] == "Сохранить"
    assert plan.target_window == "Word"


def test_parse_vision_plan():
    plan = parse_plan(
        '{"kind":"plan","summary":"Нажать лайк","steps":[{"tool":"click_vision","args":{"description":"лайк"}}]}'
    )
    assert plan.is_actionable and plan.steps[0].tool == "click_vision"
    assert plan.steps[0].args["description"] == "лайк"


def test_parse_clarify_and_unsupported():
    plan = parse_plan('{"kind":"clarify","question":"В каком окне сохранить?"}')
    assert plan.kind == "clarify" and "окне" in plan.question
    plan = parse_plan('{"kind":"unsupported","message":"Не умею это делать."}')
    assert plan.kind == "unsupported"


def test_parse_plan_rejects_unknown_tools_and_read_only_plans():
    with pytest.raises(PlanValidationError):
        parse_plan('{"kind":"plan","steps":[{"tool":"run_shell","args":{"cmd":"whoami"}}]}')
    with pytest.raises(PlanValidationError):
        parse_plan('{"kind":"plan","steps":[{"tool":"read_window","args":{}}]}')
    with pytest.raises(PlanValidationError):
        parse_plan("это не JSON")


def test_plan_prompt_contains_tools_and_no_shell():
    prompt = build_planner_prompt("нажми кнопку сохранить", "Целевое окно: Word")
    assert "click_control" in prompt
    assert "open_desktop_app" in prompt
    assert "target_window" in prompt
    assert is_desktop_title("Program Manager")
    assert not is_desktop_title("Word")
