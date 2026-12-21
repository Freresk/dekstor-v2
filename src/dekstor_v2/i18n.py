"""Small JSON translation catalog; Russian is complete, English is partial."""

from __future__ import annotations

import json
import logging
from importlib import resources

log = logging.getLogger(__name__)
_language = "ru"
_catalog: dict[str, str] = {}


def available_languages() -> list[str]:
    return ["ru", "en"]


def set_language(language: str) -> None:
    global _language, _catalog
    _language = language if language in available_languages() else "ru"
    try:
        target = resources.files("dekstor_v2").joinpath(f"resources/i18n/{_language}.json")
        _catalog = json.loads(target.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("Не удалось загрузить перевод %s: %s", _language, exc)
        _catalog = {}


def tr(key: str, default: str | None = None) -> str:
    if not _catalog:
        set_language(_language)
    return _catalog.get(key, default if default is not None else key)
