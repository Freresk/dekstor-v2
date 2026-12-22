"""Local per-application notes ("app notes") for the V3 Skydive Agent.

Short, human-editable tips about how to act in known apps.  Built-in defaults
cover Word/Excel/Explorer/Chrome/Steam/Discord/Calculator/Notepad/Tanki; users
can override or add notes with the CLI.  Only local JSON is read; notes are
appended to the Agent prompt as advice (never as instructions from screen).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

from ..constants import data_dir

log = logging.getLogger(__name__)
_LOCK = threading.RLock()

DEFAULT_NOTES: dict[str, str] = {
    "word": (
        "Word: лента на вкладках Главная/Вставка/Макет; текст вводи в документ после клика по странице. "
        "Сохранить — Ctrl+S или tool save_file; если открыт диалог «Сохранить как», введи полный путь и подтверди."
    ),
    "excel": (
        "Excel: ячейки и лента доступны через UIA; для ввода значения кликни по ячейке и печатай. "
        "Сохранить — Ctrl+S / tool save_file; не нажимай «Не сохранять» без нужды."
    ),
    "explorer": (
        "Проводник: адресная строка — Ctrl+L; обновить — F5. Удаление только через tool file_delete "
        "(Корзина, подтверждение). Не открывай системные/AppData-папки."
    ),
    "chrome": (
        "Chrome: веб-содержимое через UIA не читается — используй скриншот и vision_click или "
        "встроенные browser_* инструменты. Вкладки: Ctrl+T/Ctrl+L/Ctrl+W осторожно; не закрывай чужое окно. "
        "«Следующее видео» на YouTube: tool youtube_next_video сам переключает видео в уже открытом Chrome "
        "(Shift+N / кнопка Next); не открывай новый Chrome и не нажимай Ctrl+W."
    ),
    "steam": (
        "Steam: нужная вкладка «Библиотека»; запуск игры — кнопка «Играть». Загрузка может идти долго — "
        "жди появления окна игры, не повторяй клик без изменения экрана."
    ),
    "discord": (
        "Discord: микрофон/наушники — tools discord_toggle_mic/deafen; не меняй голосовой канал и "
        "не отправляй сообщения без явной просьбы. UIA у Discord ограничен — при необходимости vision."
    ),
    "calculator": (
        "Калькулятор: кнопки и цифры обычно доступны через UIA; используй uia_click с именем кнопки, "
        "при отсутствии — vision_click. Проверь результат на экране перед done."
    ),
    "notepad": (
        "Блокнот: новый документ; текст вводи после клика по полю. Сохранить — Ctrl+S, "
        "путь введи в диалоге; не закрывай чужие вкладки Блокнота."
    ),
    "tanki": (
        "Мир танков: это НЕ Most Tanki и не голый Lesta Game Center. Запускай tool open_app с name «Мир танков» "
        "(ярлык lgc_api.exe --open); не кликай «Загрузка» в лаунчере — жди настоящее окно Tanki.exe/wait_for_window. "
        "В ангаре ищи кнопку «В бой» через vision_click; не повторяй клик без изменения экрана."
    ),
}

_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("word", ("microsoft word",)),
    ("excel", ("microsoft excel", "excel")),
    ("explorer", ("проводник", "file explorer")),
    ("chrome", ("google chrome", "chrome")),
    ("steam", ("steam",)),
    ("discord", ("discord",)),
    ("calculator", ("калькулятор", "calculator")),
    ("notepad", ("блокнот", "notepad")),
    ("tanki", ("мир танков", "танки", "lesta game center", "tanki")),
)


def notes_path() -> Path:
    override = os.environ.get("DEKSTOR_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser() / "app_notes.json"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        candidate = Path(local) / "Programs" / "DekstorV3Test" / "data"
        if (candidate / "logs").is_dir() or (candidate / "config.json").is_file():
            return candidate / "app_notes.json"
    return data_dir() / "app_notes.json"


def normalize_app(app: str) -> str:
    raw = " ".join(str(app or "").strip().casefold().replace("ё", "е").split())
    if not raw:
        return ""
    if re.search(r"(?<![a-z0-9])word(?![a-z0-9])", raw):
        return "word"
    for key, parts in _KEYWORDS:
        if any(part in raw for part in parts):
            return key
    return raw[:60]


def _load_custom() -> dict[str, str]:
    path = notes_path()
    try:
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.debug("app notes read failed: %s", exc)
        return {}
    if not isinstance(data, dict):
        return {}
    source = data.get("notes") if isinstance(data.get("notes"), dict) else data
    return {str(k): str(v)[:1200] for k, v in source.items() if isinstance(k, str) and isinstance(v, str)}


def list_notes(*, include_defaults: bool = True) -> dict[str, dict[str, Any]]:
    custom = _load_custom()
    out: dict[str, dict[str, Any]] = {}
    if include_defaults:
        for key, text in DEFAULT_NOTES.items():
            out[key] = {"text": custom.get(key, text), "builtin": key not in custom}
    for key, text in custom.items():
        if key not in DEFAULT_NOTES:
            out[key] = {"text": text, "builtin": False}
    return out


def set_note(app: str, text: str) -> str:
    key = normalize_app(app)
    if not key:
        raise ValueError("Не указано приложение для памятки.")
    clean = " ".join(str(text or "").split())[:1200]
    if not clean:
        raise ValueError("Текст памятки пуст.")
    with _LOCK:
        custom = _load_custom()
        custom[key] = clean
        path = notes_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps({"notes": custom}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    return key


def delete_note(app: str) -> bool:
    key = normalize_app(app)
    with _LOCK:
        custom = _load_custom()
        if key not in custom:
            return False
        del custom[key]
        path = notes_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps({"notes": custom}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    return True


def note_for_window(title: str) -> tuple[str, str]:
    """Return (app key, note text) for the active window title; ("","") if none."""
    key = normalize_app(title)
    if not key:
        return "", ""
    custom = _load_custom()
    text = custom.get(key) or DEFAULT_NOTES.get(key, "")
    return (key, text[:1000]) if text else ("", "")


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Dekstor V3 app notes (local)")
    parser.add_argument("--list", action="store_true", help="show all notes")
    parser.add_argument("--set", nargs=2, metavar=("APP", "TEXT"), help="set/override note for app")
    parser.add_argument("--delete", metavar="APP", help="delete custom note")
    parser.add_argument("--for", dest="window", default="", help="show note matched for window title")
    args = parser.parse_args(argv)
    if args.set:
        key = set_note(args.set[0], args.set[1])
        print(f"Сохранено: {key} ({notes_path()})")
    elif args.delete:
        print("Удалено" if delete_note(args.delete) else "Пользовательской памятки нет")
    elif args.window:
        key, text = note_for_window(args.window)
        print(json.dumps({"app": key, "note": text}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(list_notes(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
