from __future__ import annotations

import asyncio

import pytest

from dekstor_v2.core.models import ChatMessage
from dekstor_v2.integrations.ai_chat.deepseek import AIChatService, ChatChunk, parse_sse_data
from dekstor_v2.integrations.ai_chat.ollama import OllamaClient


class FakeClient:
    def __init__(self):
        self.messages = []

    async def stream(self, messages, model=None, cancel_event=None):
        self.messages = messages
        for delta in ("Привет", ", мир"):
            yield ChatChunk(content=delta)
        yield ChatChunk(finish_reason="stop")


class FakeChatRepo:
    def __init__(self):
        self.messages = []

    def add(self, message):
        message.id = len(self.messages) + 1
        self.messages.append(message)
        return message

    def recent(self, session_id="default", limit=20):
        return [m for m in self.messages if m.session_id == session_id][-limit:]


class Config:
    class Privacy:
        store_chat_history = True

    class AI:
        model = "deepseek-chat"
        system_prompt = "Ты — Dekstor."
        context_messages = 20

    privacy = Privacy()
    ai = AI()


def test_parse_sse():
    assert parse_sse_data("data: {\"choices\": []}") == {"choices": []}
    assert parse_sse_data("data: [DONE]") is None
    assert parse_sse_data("") is None
    with pytest.raises(Exception):
        parse_sse_data("data: not-json")


def test_chat_service_streams_and_persists():
    repo = FakeChatRepo()
    client = FakeClient()
    service = AIChatService(client, repo, lambda: Config())
    answer = asyncio.run(service.ask("Привет"))
    assert answer == "Привет, мир"
    assert repo.messages[-1].role == "assistant"
    assert repo.messages[-2].role == "user"
    sent = client.messages
    assert sent[0]["role"] == "system"
    assert sent[-1]["content"] == "Привет"


class ToolClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.rounds = 0

    async def stream(self, messages, model=None, cancel_event=None, tools=None):
        self.rounds += 1
        if self.rounds == 1:
            yield ChatChunk(
                tool_calls=[
                    {
                        "index": 0,
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "get_active_window", "arguments": "{}"},
                    }
                ]
            )
        else:
            self.messages = messages
            yield ChatChunk(content="Готово")


def test_chat_service_tool_loop():
    repo = FakeChatRepo()
    client = ToolClient()
    service = AIChatService(client, repo, lambda: Config())
    calls = []

    async def handler(name, args):
        calls.append((name, args))
        return "Блокнот"

    answer = asyncio.run(
        service.ask(
            "Какое окно открыто?",
            tools=[{"type": "function", "function": {"name": "get_active_window"}}],
            tool_handler=handler,
        )
    )
    assert answer == "Готово"
    assert calls == [("get_active_window", {})]
    assert any(m.get("role") == "tool" and m.get("content") == "Блокнот" for m in client.messages)


class OllamaConfig:
    class AI:
        provider = "ollama"
        model = "deepseek-chat"
        ollama_model = "qwen2.5:7b"
        ollama_vision_model = "qwen2.5vl:7b"
        system_prompt = "Ты — Dekstor."
        context_messages = 20
        temperature = 0.7
        timeout_seconds = 30.0

    class Privacy:
        store_chat_history = True

    privacy = Privacy()
    ai = AI()


def test_ollama_provider_is_selected():
    repo = FakeChatRepo()
    deepseek = FakeClient()
    local = FakeClient()
    service = AIChatService(deepseek, repo, lambda: OllamaConfig(), ollama=local)
    asyncio.run(service.ask("Привет"))
    assert local.messages
    assert not deepseek.messages


def test_ollama_image_blocks(tmp_path):
    from PIL import Image

    image_path = tmp_path / "screen.png"
    Image.new("RGB", (32, 24), "white").save(image_path)
    text_path = tmp_path / "note.txt"
    text_path.write_text("важный текст", encoding="utf-8")
    client = OllamaClient(lambda: OllamaConfig())
    images, texts = asyncio.run(client.image_blocks([str(image_path), str(text_path)]))
    assert len(images) == 1 and len(images[0]) > 50
    assert "важный текст" in texts[0]
