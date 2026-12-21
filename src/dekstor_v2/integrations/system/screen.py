"""Read-only desktop capture for the vision channel."""

from __future__ import annotations

import logging
import time
from pathlib import Path

from ...constants import cache_dir

log = logging.getLogger(__name__)


class ScreenCaptureService:
    def capture(self) -> Path:
        try:
            from PIL import ImageGrab
        except ImportError as exc:
            raise RuntimeError("Для зрения установите Pillow.") from exc
        try:
            image = ImageGrab.grab(all_screens=True)
        except Exception as exc:
            raise RuntimeError(f"Не удалось сделать снимок экрана: {exc}") from exc
        if image.width > 1920:
            ratio = 1920 / image.width
            image = image.resize((1920, max(1, int(image.height * ratio))))
        target = Path(cache_dir()) / f"screen-vision-{int(time.time() * 1000)}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target, "PNG", optimize=True)
        return target

    def active_window_title(self) -> str:
        try:
            from .automation import UIAutomationService

            return UIAutomationService().active_window_title()
        except Exception:
            return ""
