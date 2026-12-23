"""Robustness of reasoning-model JSON calls (empty/truncated completions)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest


def _client(monkeypatch, responses):
    from dekstor_v2.integrations.ai_chat import deepseek as dsmod

    seen: list[int] = []

    class Response:
        status_code = 200
        text = ""

        def __init__(self, finish, content, reasoning=""):
            self.finish = finish
            self.content = content
            self.reasoning = reasoning

        def json(self):
            return {
                "choices": [{
                    "finish_reason": self.finish,
                    "message": {
                        "content": self.content,
                        "reasoning_content": self.reasoning,
                    },
                }],
                "usage": {},
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers, json):
            seen.append(int(json["max_tokens"]))
            return Response(*responses[len(seen) - 1])

    monkeypatch.setattr(dsmod.httpx, "AsyncClient", FakeAsyncClient)

    class Secrets:
        def get_api_key(self):
            return "test-key"

    cfg = SimpleNamespace(
        ai=SimpleNamespace(api_base="https://api.deepseek.test/v1", model="deepseek-flash", temperature=0.0)
    )
    return dsmod.DeepSeekClient(Secrets(), lambda: cfg), dsmod, seen


def test_complete_retries_empty_reasoning_budget_and_truncated_json(monkeypatch):
    client, dsmod, seen = _client(
        monkeypatch,
        [
            ("length", "", "длинные рассуждения"),
            ("length", '{"cards":["часть', "ещё рассуждения"),
            ("stop", '{"cards":["а","б"]}', ""),
        ],
    )
    raw = asyncio.run(
        client.complete(
            [{"role": "user", "content": "Верни JSON"}],
            model="deepseek-flash",
            max_tokens=900,
            response_format={"type": "json_object"},
        )
    )
    assert raw == '{"cards":["а","б"]}'
    # The retry increases the token budget because reasoning shares it with content.
    assert seen == [900, 1800, 3600]


def test_complete_empty_answer_has_clear_reason_instead_of_not_json(monkeypatch):
    client, dsmod, seen = _client(
        monkeypatch,
        [("length", "", "рассуждения")] * 4,
    )
    with pytest.raises(dsmod.AIRequestError) as exc:
        asyncio.run(
            client.complete(
                [{"role": "user", "content": "Верни JSON"}],
                model="deepseek-flash",
                max_tokens=900,
                response_format={"type": "json_object"},
            )
        )
    message = str(exc.value)
    assert "пустой ответ" in message
    assert "лимит токенов" in message
    assert "vision" not in message.casefold()
    assert seen == [900, 1800, 3600, 4096]


def test_skydive_planner_retries_empty_model_answer_more_than_once():
    from dekstor_v2.operator import skydive as sk

    class FakeDeepSeek:
        def __init__(self):
            self.calls = []

        async def attachment_blocks(self, paths):
            return ([{"type": "text", "text": "shot"}], [])

        async def complete(self, messages, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) < 3:
                return ""
            return '{"action":"done","summary":"ок"}'

    fake = FakeDeepSeek()
    agent = sk.SkydiveAgent(fake, show_overlay=False, action_speed="fast")
    shot = SimpleNamespace(path="shot.png", width=1920, height=1080, left=0, top=0)
    data = asyncio.run(agent._plan("задача", shot, [], "Word", "Word"))
    assert data["action"] == "done"
    assert len(fake.calls) == 3
    assert fake.calls[0]["max_tokens"] >= 2048


def test_parse_json_error_distinguishes_empty_from_malformed():
    from dekstor_v2.operator.vision import OperatorVisionError, _parse_json_object

    with pytest.raises(OperatorVisionError, match="пустой ответ"):
        _parse_json_object("")
    with pytest.raises(OperatorVisionError, match="некорректный JSON"):
        _parse_json_object("not-json")
