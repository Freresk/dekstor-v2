"""Local Ollama adapter for the Skydive Agent.

The Agent was originally DeepSeek-only (vision + JSON planning through the
OpenAI-compatible client).  This adapter exposes the same small interface
(attachment_blocks / complete) on top of OllamaClient so local mode can drive
the Agent with a vision model such as gemma4:e2b — no screen ever leaves the PC.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)


class OllamaSkydiveAdapter:
    def __init__(self, ollama: Any, *, model: str = "gemma4:e2b") -> None:
        self.ollama = ollama
        self.model = str(model or "gemma4:e2b")

    async def attachment_blocks(self, paths: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
        images, texts = await self.ollama.image_blocks(paths)
        blocks: list[dict[str, Any]] = [
            {"type": "text", "text": "\n".join(texts)[:12000] or "Скриншот экрана."}
        ]
        for image in images[:3]:
            blocks.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{image}"},
            })
        return blocks, []

    async def complete(
        self, messages: list[dict[str, Any]], model: str | None = None,
        max_tokens: int = 900, response_format: Any = None, **kwargs: Any,
    ) -> str:
        # response_format is a DeepSeek API hint; the JSON-only instruction is
        # already in the Skydive system prompt.  OllamaClient resolves missing
        # models and disables hidden "thinking" for speed.
        return await self.ollama.complete(messages, model=self.model, max_tokens=max_tokens)

