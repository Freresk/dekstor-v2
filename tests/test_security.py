from __future__ import annotations

import pytest

from dekstor_v2.core.security import evaluate_condition, render, safe_eval


def test_render_nested():
    values = {"query": "котики", "last": {"data": {"status": 200}}}
    assert render("https://x/?q={query}", values) == "https://x/?q=котики"
    assert render({"value": "{last.data.status}"}, values) == {"value": "200"}
    assert render("{missing}", values) == "{missing}"


def test_safe_eval_boolean_and_functions():
    assert safe_eval("last.success and contains(last.message, 'ok')", {"last": {"success": True, "message": "all ok"}})
    assert not safe_eval("last.success and last.data.status == 500", {"last": {"success": True, "data": {"status": 200}}})
    assert safe_eval("len(items) > 1", {"items": [1, 2]})


def test_safe_eval_rejects_code_execution():
    with pytest.raises(ValueError):
        safe_eval("__import__('os').system('whoami')", {})
    with pytest.raises(ValueError):
        safe_eval("open('x')", {})


def test_condition_left_op_right():
    assert evaluate_condition({"left": "{status}", "op": "eq", "right": "200"}, {"status": 200})
    assert evaluate_condition({"left": "hello world", "op": "contains", "right": "world"}, {})
    assert not evaluate_condition({"expression": "last.success"}, {"last": {"success": False}})
