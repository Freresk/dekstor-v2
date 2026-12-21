"""Local AI provider backed by Ollama (text, vision and tools)."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import httpx

from .deepseek import (
    AIConfigurationError,
    AIRequestCancelled,
    AIRequestError,
    ChatChunk,
)

log = logging.getLogger(__name__)

_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
_TEXT_SUFFIXES = {
    ".txt", ".md", ".csv", ".json", ".py", ".log", ".xml", ".yaml", ".yml",
    ".html", ".css", ".js", ".ts", ".ini", ".cfg", ".sql", ".toml",
}


def _flatten(content: Any) -> tuple[str, list[str]]:
    """Convert DeepSeek-style content blocks to Ollama text + images."""
    if isinstance(content, str):
        return content, []
    if not isinstance(content, list):
        return str(content or ""), []
    texts: list[str] = []
    images: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            texts.append(str(block.get("text", "")))
        elif kind == "image_url":
            url = str((block.get("image_url") or {}).get("url", ""))
            if url.startswith("data:") and "," in url:
                images.append(url.split(",", 1)[1])
        elif kind == "file":
            texts.append("[Файл: локальная модель не поддерживает PDF/Office как file_id]")
    return "\n".join(text for text in texts if text), images


def _normalize_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role", "user")
        text, images = _flatten(message.get("content"))
        item: dict[str, Any] = {"role": role, "content": text}
        if images:
            item["images"] = images
        if message.get("images"):
            item["images"] = [str(x) for x in message["images"]]
        if message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                function = call.get("function", call)
                arguments = function.get("arguments", {})
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except ValueError:
                        arguments = {}
                calls.append({"function": {"name": function.get("name", ""), "arguments": arguments}})
            item["tool_calls"] = calls
        if message.get("tool_name"):
            item["tool_name"] = message["tool_name"]
        normalized.append(item)
    return normalized


def _to_tool_calls(raw: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return result
    for index, call in enumerate(raw):
        function = call.get("function", call) if isinstance(call, dict) else {}
        name = str(function.get("name", ""))
        arguments = function.get("arguments", {})
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False)
        result.append(
            {
                "index": index,
                "id": str(call.get("id") or f"ollama-{index}"),
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
        )
    return result


class OllamaClient:
    def __init__(self, config_provider: Callable[[], Any]) -> None:
        self.config_provider = config_provider

    def _config(self):
        return self.config_provider()

    def base_url(self) -> str:
        return (str(self._config().ai.ollama_url or "http://127.0.0.1:11434")).rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self._config().ai.ollama_model)

    def _model(self, model: str | None = None) -> str:
        selected = (model or self._config().ai.ollama_model or "").strip()
        if not selected:
            raise AIConfigurationError(
                "Локальная модель Ollama не выбрана. Настройки → ИИ → Ollama."
            )
        return selected

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self.base_url()}/api/tags")
                response.raise_for_status()
                data = response.json()
                return sorted(
                    str(item.get("name", ""))
                    for item in data.get("models", [])
                    if item.get("name")
                )
        except httpx.ConnectError as exc:
            raise AIRequestError(
                "Ollama не запущена. Установите Ollama и проверьте http://127.0.0.1:11434."
            ) from exc
        except Exception as exc:
            raise AIRequestError(f"Не удалось получить список моделей Ollama: {exc}") from exc

    async def test_connection(self, model: str | None = None) -> str:
        return await self.complete(
            [{"role": "user", "content": "Ответь одним словом: готов"}],
            model=model,
            max_tokens=64,
        )

    async def image_blocks(
        self,
        attachments: list[str],
        on_progress=None,
        cancel_event=None,
    ) -> tuple[list[str], list[str]]:
        """Read local images/text for an Ollama vision message."""
        from PIL import Image

        images: list[str] = []
        texts: list[str] = []
        total = len(attachments)
        for index, value in enumerate(attachments, start=1):
            if cancel_event is not None and cancel_event.is_set():
                raise AIRequestCancelled("Запрос отменён")
            path = Path(value)
            if not path.is_file():
                continue
            suffix = path.suffix.casefold()
            if suffix in _IMAGE_SUFFIXES:
                with Image.open(path) as image:
                    image = image.convert("RGB")
                    image.thumbnail((1600, 1600))
                    buffer = io.BytesIO()
                    image.save(buffer, format="JPEG", quality=85)
                images.append(base64.b64encode(buffer.getvalue()).decode("ascii"))
            elif suffix in _TEXT_SUFFIXES:
                text = path.read_text(encoding="utf-8", errors="ignore")
                texts.append(f"--- {path.name} ---\n{text[:20000]}")
            else:
                raise AIRequestError(
                    f"Локальный режим не читает {path.name}. PDF/Office отправьте через DeepSeek."
                )
            if on_progress is not None:
                on_progress(index, total, path.name, 100)
        return images, texts

    async def stream(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        cancel_event=None,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[ChatChunk]:
        config = self._config()
        selected = self._model(model)
        payload: dict[str, Any] = {
            "model": selected,
            "messages": _normalize_messages(messages),
            "stream": True,
            "options": {
                "temperature": float(getattr(config.ai, "temperature", 0.7)),
                "num_ctx": 8192,
            },
        }
        if tools:
            payload["tools"] = tools
        try:
            async with httpx.AsyncClient(timeout=max(10.0, float(config.ai.timeout_seconds) * 3)) as client:
                async with client.stream(
                    "POST", f"{self.base_url()}/api/chat", json=payload
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="ignore")[:400]
                        raise AIRequestError(f"Ollama: ошибка {response.status_code}: {body}")
                    produced = False
                    async for line in response.aiter_lines():
                        if cancel_event is not None and cancel_event.is_set():
                            raise AIRequestCancelled("Запрос отменён")
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except ValueError:
                            continue
                        if data.get("error"):
                            raise AIRequestError(f"Ollama: {data['error']}")
                        message = data.get("message") or {}
                        content = str(message.get("content") or "")
                        reasoning = str(message.get("thinking") or "")
                        calls = _to_tool_calls(message.get("tool_calls"))
                        finish = data.get("done_reason") if data.get("done") else None
                        if content or reasoning or calls or finish:
                            produced = True
                            yield ChatChunk(
                                content=content,
                                reasoning=reasoning,
                                finish_reason=finish,
                                tool_calls=calls,
                            )
                    if not produced:
                        raise AIRequestError("Ollama вернула пустой ответ.")
        except AIRequestError:
            raise
        except httpx.TimeoutException as exc:
            raise AIRequestError("Ollama не ответила вовремя. Модель может быть слишком тяжёлой.") from exc
        except httpx.ConnectError as exc:
            raise AIRequestError(
                "Ollama не запущена. Установите Ollama и проверьте http://127.0.0.1:11434."
            ) from exc
        except Exception as exc:
            raise AIRequestError(f"Ошибка Ollama: {exc}") from exc

    async def complete(
        self,
        messages: list[dict[str, Any]],
        model: str | None = None,
        max_tokens: int = 128,
    ) -> str:
        config = self._config()
        selected = self._model(model)
        payload = {
            "model": selected,
            "messages": _normalize_messages(messages),
            "stream": False,
            "options": {
                "temperature": float(getattr(config.ai, "temperature", 0.7)),
                "num_predict": max_tokens,
                "num_ctx": 8192,
            },
        }
        try:
            async with httpx.AsyncClient(timeout=max(10.0, float(config.ai.timeout_seconds) * 3)) as client:
                response = await client.post(f"{self.base_url()}/api/chat", json=payload)
                if response.status_code >= 400:
                    raise AIRequestError(f"Ollama: ошибка {response.status_code}: {response.text[:400]}")
                data = response.json()
                if data.get("error"):
                    raise AIRequestError(f"Ollama: {data['error']}")
                message = data.get("message") or {}
                text = str(message.get("content") or "").strip()
                if not text:
                    # Reasoning models may spend the whole small budget on
                    # "thinking" and return an empty content field.
                    text = str(message.get("thinking") or "").strip()
                return text
        except AIRequestError:
            raise
        except httpx.TimeoutException as exc:
            raise AIRequestError("Ollama не ответила вовремя.") from exc
        except httpx.ConnectError as exc:
            raise AIRequestError(
                "Ollama не запущена. Установите Ollama и проверьте http://127.0.0.1:11434."
            ) from exc
        except Exception as exc:
            raise AIRequestError(f"Ошибка Ollama: {exc}") from exc
