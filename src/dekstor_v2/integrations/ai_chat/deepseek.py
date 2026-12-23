"""Streaming DeepSeek API client with validated SSE handling."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import mimetypes
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ...constants import DEFAULT_API_BASE
from ...core.models import ChatMessage

log = logging.getLogger(__name__)


class AIConfigurationError(RuntimeError):
    pass


class AIRequestError(RuntimeError):
    pass


class AIRequestCancelled(AIRequestError):
    pass


class _ProgressReader(io.BytesIO):
    def __init__(self, data: bytes, callback=None, cancel_event=None) -> None:
        super().__init__(data)
        self._total = len(data)
        self._callback = callback
        self._cancel = cancel_event

    def read(self, size: int = -1) -> bytes:
        if self._cancel is not None and self._cancel.is_set():
            raise AIRequestCancelled("Запрос отменён")
        data = super().read(size)
        if self._callback is not None:
            self._callback(min(self._total, self.tell()), self._total)
        return data


@dataclass(slots=True)
class ChatChunk:
    content: str = ""
    reasoning: str = ""
    finish_reason: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


def parse_sse_data(raw: str) -> dict[str, Any] | None:
    """Parse one SSE ``data:`` payload. Returns ``None`` for [DONE]/keepalives."""
    raw = raw.strip()
    if not raw or raw == "[DONE]":
        return None
    if raw.startswith("data:"):
        raw = raw[5:].strip()
    if not raw or raw == "[DONE]":
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AIRequestError("DeepSeek вернул некорректный поток данных") from exc
    if not isinstance(value, dict):
        raise AIRequestError("DeepSeek вернул неожиданный формат ответа")
    return value


def _api_error_message(status: int, body: str) -> str:
    detail = ""
    try:
        payload = json.loads(body)
        detail = str(payload.get("error", {}).get("message", "")).strip()
    except (ValueError, AttributeError):
        detail = body.strip()[:400]
    if status == 401:
        return "Неверный API-ключ DeepSeek. Проверьте ключ в настройках → ИИ."
    if status == 402:
        return "На балансе DeepSeek недостаточно средств."
    if status == 429:
        return "DeepSeek ограничил частоту запросов. Подождите немного."
    if status >= 500:
        return "Сервер DeepSeek временно недоступен. Попробуйте ещё раз."
    return detail or f"DeepSeek вернул ошибку HTTP {status}."


class DeepSeekClient:
    def __init__(
        self,
        secret_store,
        config_provider: Callable[[], Any],
    ) -> None:
        self.secret_store = secret_store
        self.config_provider = config_provider

    def _config(self):
        return self.config_provider()

    def api_key(self) -> str:
        key = self.secret_store.get_api_key() if self.secret_store is not None else None
        if not key:
            raise AIConfigurationError(
                "API-ключ DeepSeek не задан. Откройте Настройки → ИИ и сохраните ключ."
            )
        return key

    @property
    def configured(self) -> bool:
        try:
            return bool(self.secret_store and self.secret_store.get_api_key())
        except Exception:
            return False

    def _messages(self, messages: list[dict[str, Any]], model: str) -> list[dict[str, Any]]:
        return messages

    async def upload_file(
        self,
        path: Path,
        purpose: str,
        on_progress=None,
        cancel_event=None,
    ) -> str:
        key = self.api_key()
        config = self._config()
        base = (config.ai.api_base or DEFAULT_API_BASE).rstrip("/")
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        reader = _ProgressReader(path.read_bytes(), on_progress, cancel_event)
        parts = [
            ("purpose", (None, purpose)),
            ("file", (path.name, reader, mime)),
        ]
        headers = {"Authorization": f"Bearer {key}", "User-Agent": "DekstorV2/2.2"}
        timeout = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.post(f"{base}/files", headers=headers, files=parts)
            if response.status_code != 200:
                raise AIRequestError(_api_error_message(response.status_code, response.text))
            payload = response.json()
        file_id = str(payload.get("id") or "").strip()
        if not file_id:
            raise AIRequestError("DeepSeek не вернул file_id загруженного файла.")
        return file_id

    async def delete_file(self, file_id: str) -> None:
        try:
            key = self.api_key()
            config = self._config()
            base = (config.ai.api_base or DEFAULT_API_BASE).rstrip("/")
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.delete(
                    f"{base}/files/{file_id}",
                    headers={"Authorization": f"Bearer {key}", "User-Agent": "DekstorV2/2.2"},
                )
        except Exception:
            log.debug("Could not delete uploaded file %s", file_id, exc_info=True)

    async def attachment_blocks(
        self,
        attachments: list[str],
        on_progress=None,
        cancel_event=None,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        blocks: list[dict[str, Any]] = []
        uploaded: list[str] = []
        text_suffixes = {
            ".txt", ".md", ".csv", ".json", ".py", ".log", ".xml", ".yaml", ".yml",
            ".html", ".css", ".js", ".ts", ".ini", ".cfg", ".sql", ".toml",
        }
        total = len(attachments[:5])
        for index, value in enumerate(attachments[:5], start=1):
            if cancel_event is not None and cancel_event.is_set():
                raise AIRequestCancelled("Запрос отменён")
            if on_progress is not None:
                on_progress(index, total, Path(value).name, 0)
            path = Path(value)
            if not path.is_file():
                continue
            suffix = path.suffix.casefold()
            if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                from PIL import Image

                image = Image.open(path)
                image.thumbnail((2000, 2000))
                if image.mode not in {"RGB", "L"}:
                    image = image.convert("RGB")
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=85)
                encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
                blocks.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{encoded}", "detail": "auto"},
                    }
                )
                blocks.append({"type": "text", "text": f"Изображение: {path.name}"})
                continue
            if suffix in text_suffixes:
                text = path.read_text(encoding="utf-8", errors="replace")[:20000]
                blocks.append(
                    {"type": "text", "text": f"Содержимое файла {path.name}:\n{text}"}
                )
                continue
            purpose = "text_recognition" if suffix in {".pdf", ".doc", ".docx", ".ppt", ".pptx"} else "user_data"

            def progress(sent: int, size: int, *, _index=index, _name=path.name) -> None:
                if on_progress is not None and size:
                    on_progress(_index, total, _name, int(round(sent * 100 / size)))

            file_id = await self.upload_file(
                path, purpose, on_progress=progress, cancel_event=cancel_event
            )
            uploaded.append(file_id)
            blocks.append({"type": "file", "file_id": file_id})
            if on_progress is not None:
                on_progress(index, total, path.name, 100)
        return blocks, uploaded

    async def stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        tools: list[dict[str, Any]] | None = None,
        cancel_event=None,
    ) -> AsyncIterator[ChatChunk]:
        config = self._config()
        selected = model or config.ai.model
        key = self.api_key()
        base = (config.ai.api_base or DEFAULT_API_BASE).rstrip("/")
        payload: dict[str, Any] = {
            "model": selected,
            "messages": messages,
            "stream": True,
        }
        if selected == "deepseek-chat":
            payload["temperature"] = config.ai.temperature if temperature is None else temperature
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        timeout = httpx.Timeout(connect=10.0, read=max(10.0, config.ai.timeout_seconds), write=30.0, pool=10.0)
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": "DekstorV2/2.0",
        }
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                async with client.stream("POST", f"{base}/chat/completions", headers=headers, json=payload) as response:
                    if response.status_code != 200:
                        body = (await response.aread()).decode("utf-8", errors="replace")
                        raise AIRequestError(_api_error_message(response.status_code, body))
                    produced = False
                    async for line in response.aiter_lines():
                        if cancel_event is not None and cancel_event.is_set():
                            raise AIRequestCancelled("Запрос отменён")
                        if not line or not line.startswith("data:"):
                            continue
                        data = parse_sse_data(line)
                        if data is None:
                            continue
                        choices = data.get("choices")
                        if not isinstance(choices, list) or not choices:
                            continue
                        choice = choices[0] if isinstance(choices[0], dict) else {}
                        delta = choice.get("delta") or {}
                        content = delta.get("content") or ""
                        reasoning = delta.get("reasoning_content") or ""
                        calls = delta.get("tool_calls") or []
                        finish = choice.get("finish_reason")
                        if content or reasoning or calls or finish:
                            produced = True
                            yield ChatChunk(
                                content=str(content),
                                reasoning=str(reasoning),
                                finish_reason=finish,
                                tool_calls=calls if isinstance(calls, list) else [],
                            )
                    if not produced:
                        raise AIRequestError("DeepSeek вернул пустой ответ.")
        except httpx.TimeoutException as exc:
            raise AIRequestError("DeepSeek не ответил вовремя (таймаут).") from exc
        except httpx.HTTPError as exc:
            raise AIRequestError(f"Сеть недоступна: {exc}") from exc

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int = 16,
        response_format: dict | None = None,
    ) -> str:
        """Non-streaming request used by the planner and vision tools.

        ``deepseek-flash`` is a reasoning model: ``max_tokens`` covers both
        hidden reasoning tokens and the final answer.  A modest budget (the
        old 600–900) is sometimes consumed entirely by reasoning, producing
        ``finish_reason="length"`` with **empty content**.  Callers then saw
        "Vision-модель вернула не JSON." even though the request succeeded.
        Retry such incomplete completions with a larger budget.  This is the
        primary fix; retry loops in the planner still cover network/search
        hiccups and malformed (non-empty) JSON.
        """
        config = self._config()
        selected = model or config.ai.model
        key = self.api_key()
        base = (config.ai.api_base or DEFAULT_API_BASE).rstrip("/")
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        timeout = httpx.Timeout(connect=10.0, read=35.0, write=15.0, pool=10.0)
        initial = max(16, int(max_tokens))
        budgets: list[int] = [initial]
        while budgets[-1] < 4096 and len(budgets) < 4:
            budgets.append(min(4096, max(budgets[-1] * 2, 1024)))
        last_finish: str | None = None
        last_reasoning = 0
        last_content = ""
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                for budget_index, budget in enumerate(budgets):
                    payload: dict[str, Any] = {
                        "model": selected,
                        "messages": messages,
                        "stream": False,
                        "max_tokens": budget,
                    }
                    if selected == "deepseek-chat":
                        payload["temperature"] = 0.0 if temperature is None else temperature
                    if response_format is not None:
                        payload["response_format"] = response_format
                    response = await client.post(
                        f"{base}/chat/completions", headers=headers, json=payload
                    )
                    if response.status_code != 200:
                        raise AIRequestError(_api_error_message(response.status_code, response.text))
                    data = response.json()
                    choices = data.get("choices") or []
                    if not choices:
                        raise AIRequestError("DeepSeek вернул пустой ответ.")
                    choice = choices[0] if isinstance(choices[0], dict) else {}
                    message = choice.get("message") or {}
                    content = str(message.get("content") or "")
                    finish = choice.get("finish_reason")
                    reasoning = str(message.get("reasoning_content") or "")
                    last_finish = str(finish) if finish is not None else None
                    last_reasoning = len(reasoning)
                    last_content = content
                    # JSON mode + finish_reason=length means the JSON was cut
                    # off mid-object.  Empty content with length means all
                    # tokens were spent on hidden reasoning.  Both are
                    # incomplete, not valid answers.
                    incomplete = (
                        not content
                        or (response_format is not None and str(finish) == "length")
                    )
                    if not incomplete:
                        return content
                    if budget_index + 1 < len(budgets):
                        log.warning(
                            "DeepSeek incomplete completion (finish=%s, content_chars=%d, "
                            "reasoning_chars=%d, max_tokens=%d); retrying with max_tokens=%d",
                            finish, len(content), len(reasoning), budget, budgets[budget_index + 1],
                        )
                        await asyncio.sleep(0.3 + 0.2 * budget_index)
                        continue
                    break
            if not last_content:
                hint = (
                    " Модель израсходовала весь лимит токенов на рассуждение и не выдала ответ."
                    if last_finish == "length" or last_reasoning
                    else ""
                )
                raise AIRequestError(
                    f"DeepSeek вернул пустой ответ (finish_reason={last_finish or '—'}, "
                    f"max_tokens={budgets[-1]}).{hint}"
                )
            if response_format is not None and last_finish == "length":
                raise AIRequestError(
                    f"DeepSeek вернул обрезанный JSON (finish_reason=length, "
                    f"max_tokens={budgets[-1]}, длина ответа={len(last_content)})."
                )
            return last_content
        except httpx.TimeoutException as exc:
            raise AIRequestError("DeepSeek не ответил вовремя.") from exc
        except httpx.HTTPError as exc:
            raise AIRequestError(f"Сеть недоступна: {exc}") from exc
        except ValueError as exc:
            raise AIRequestError("DeepSeek вернул некорректный JSON.") from exc


class AIChatService:
    """Owns chat history, context assembly and streaming side effects."""

    def __init__(
        self,
        client: DeepSeekClient,
        chat_repo,
        config_provider: Callable[[], Any],
        event_bus=None,
        ollama=None,
    ) -> None:
        self.client = client
        self.chat_repo = chat_repo
        self.config_provider = config_provider
        self.event_bus = event_bus
        self.ollama = ollama

    def _emit(self, signal: str, *args: Any) -> None:
        if self.event_bus is None:
            return
        try:
            getattr(self.event_bus, signal).emit(*args)
        except Exception:
            log.debug("EventBus signal %s failed", signal, exc_info=True)

    def messages_for(self, text: str, session_id: str = "default") -> list[dict[str, str]]:
        config = self.config_provider()
        history: list[ChatMessage] = []
        if config.privacy.store_chat_history:
            history = self.chat_repo.recent(session_id, config.ai.context_messages)
        messages = [{"role": "system", "content": config.ai.system_prompt.strip()}]
        for message in history:
            if message.role in {"user", "assistant"} and message.content.strip():
                messages.append({"role": message.role, "content": message.content})
        # The current message may already be the last stored user message.
        if not history or history[-1].role != "user" or history[-1].content != text:
            messages.append({"role": "user", "content": text})
        else:
            # Avoid duplicate current turn while keeping older context.
            pass
        return messages

    async def ask(
        self,
        text: str,
        *,
        session_id: str = "default",
        model: str | None = None,
        attachments: list[str] | None = None,
        cancel_event=None,
        on_attachment_progress: Callable[[int, int, str, int], None] | None = None,
        on_delta: Callable[[str], Awaitable[None] | None] | None = None,
        on_reasoning: Callable[[str], Awaitable[None] | None] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_handler: Callable[[str, dict[str, Any]], Awaitable[str]] | None = None,
        system_suffix: str = "",
        provider_override: str | None = None,
    ) -> str:
        config = self.config_provider()
        text = text.strip()
        if not text:
            raise AIRequestError("Пустое сообщение")
        provider = provider_override or getattr(config.ai, "provider", "deepseek")
        use_ollama = provider == "ollama" and self.ollama is not None
        client = self.ollama if use_ollama else self.client
        if use_ollama:
            selected_model = (
                (config.ai.ollama_vision_model or config.ai.ollama_model)
                if attachments
                else (config.ai.ollama_model or model or "")
            )
        else:
            selected_model = "deepseek-flash" if attachments else (model or config.ai.model)
        if config.privacy.store_chat_history:
            self.chat_repo.add(
                ChatMessage(
                    role="user",
                    content=text,
                    model=selected_model,
                    session_id=session_id,
                )
            )
        messages = self.messages_for(text, session_id)
        if messages[-1].get("content") != text:
            messages.append({"role": "user", "content": text})
        if system_suffix and messages and messages[0].get("role") == "system":
            messages[0]["content"] = str(messages[0].get("content", "")) + "\n\n" + system_suffix
        uploaded: list[str] = []
        pieces: list[str] = []
        reasoning_pieces: list[str] = []
        try:
            if attachments:
                if cancel_event is not None and cancel_event.is_set():
                    raise AIRequestCancelled("Запрос отменён")
                if use_ollama:
                    images, texts = await client.image_blocks(
                        attachments,
                        on_progress=on_attachment_progress,
                        cancel_event=cancel_event,
                    )
                    message = {"role": "user", "content": text}
                    if texts:
                        message["content"] = text + "\n\n" + "\n\n".join(texts)
                    if images:
                        message["images"] = images
                    messages[-1] = message
                else:
                    blocks, uploaded = await self.client.attachment_blocks(
                        attachments,
                        on_progress=on_attachment_progress,
                        cancel_event=cancel_event,
                    )
                    if blocks:
                        messages[-1] = {
                            "role": "user",
                            "content": [{"type": "text", "text": text}, *blocks],
                        }
            for round_index in range(6):
                tool_calls: dict[int, dict[str, Any]] = {}
                round_pieces: list[str] = []
                stream_kwargs: dict[str, Any] = {
                    "model": selected_model,
                    "cancel_event": cancel_event,
                }
                if tools:
                    stream_kwargs["tools"] = tools
                async for chunk in client.stream(messages, **stream_kwargs):
                    if chunk.reasoning:
                        reasoning_pieces.append(chunk.reasoning)
                        self._emit("chat_reasoning", chunk.reasoning)
                        if on_reasoning is not None:
                            result = on_reasoning(chunk.reasoning)
                            if asyncio.iscoroutine(result):
                                await result
                    if chunk.content:
                        pieces.append(chunk.content)
                        round_pieces.append(chunk.content)
                        self._emit("chat_delta", chunk.content)
                        if on_delta is not None:
                            result = on_delta(chunk.content)
                            if asyncio.iscoroutine(result):
                                await result
                    for raw_call in chunk.tool_calls or []:
                        index = int(raw_call.get("index", 0))
                        function = raw_call.get("function") or {}
                        call = tool_calls.setdefault(
                            index,
                            {
                                "id": str(raw_call.get("id") or f"call-{round_index}-{index}"),
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if raw_call.get("id"):
                            call["id"] = str(raw_call["id"])
                        name = str(function.get("name", ""))
                        arguments = function.get("arguments", "")
                        if name:
                            call["function"]["name"] = name
                        if arguments:
                            call["function"]["arguments"] += (
                                arguments if isinstance(arguments, str) else json.dumps(arguments)
                            )
                if not tool_calls:
                    break
                if not tools or tool_handler is None:
                    raise AIRequestError("Модель предложила действие, но управление компьютером выключено.")
                normalized: list[dict[str, Any]] = []
                for index in sorted(tool_calls):
                    call = tool_calls[index]
                    try:
                        args = json.loads(call["function"]["arguments"] or "{}")
                    except ValueError:
                        args = {}
                    if not isinstance(args, dict):
                        args = {}
                    call["function"]["arguments"] = json.dumps(args, ensure_ascii=False)
                    normalized.append(call)
                messages.append(
                    {
                        "role": "assistant",
                        "content": "".join(round_pieces),
                        "tool_calls": normalized,
                    }
                )
                for call in normalized:
                    name = call["function"]["name"]
                    args = json.loads(call["function"]["arguments"] or "{}")
                    result = await tool_handler(name, args)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": str(result),
                            "tool_name": name,
                        }
                    )
            else:
                raise AIRequestError(
                    "ИИ превысил лимит шагов управления. Остановитесь и уточните задачу."
                )
        except Exception:
            raise
        finally:
            for file_id in uploaded:
                await self.client.delete_file(file_id)
        answer = "".join(pieces).strip()
        if not answer:
            if reasoning_pieces:
                answer = "".join(reasoning_pieces).strip()
            else:
                raise AIRequestError("ИИ вернул пустой ответ.")
        if config.privacy.store_chat_history:
            self.chat_repo.add(
                ChatMessage(
                    role="assistant",
                    content=answer,
                    model=selected_model,
                    session_id=session_id,
                )
            )
        self._emit("chat_finished", answer)
        self._emit("history_changed")
        return answer

    async def plan_command(
        self,
        text: str,
        *,
        system_prompt: str,
        max_tokens: int = 1200,
    ) -> str:
        """Return a raw JSON plan for the operator command dispatcher.

        This intentionally does not write to chat history and does not execute
        tools.  The controller validates the JSON before anything happens.
        """
        config = self.config_provider()
        provider = getattr(config.ai, "provider", "deepseek")
        use_ollama = provider == "ollama" and self.ollama is not None
        client = self.ollama if use_ollama else self.client
        selected = (
            (config.ai.ollama_model or "")
            if use_ollama
            else (config.ai.model or "")
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ]
        return await client.complete(messages, model=selected or None, max_tokens=max_tokens)

    async def test_connection(self, model: str | None = None) -> str:
        return await self.client.complete(
            [
                {"role": "system", "content": "Отвечай одним словом."},
                {"role": "user", "content": "Скажи «готов»."},
            ],
            model=model,
            max_tokens=8,
        )
