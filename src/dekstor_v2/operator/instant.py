"""Deterministic, model-free commands for the most common desktop actions.

Inspired by Opensky/Freefall local command grammars.  Only short, unambiguous
requests are matched here; anything else goes to the normal planner/Agent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class InstantCommand:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


_OPEN_APP_ALIASES: dict[str, str] = {
    "word": "Word",
    "ворд": "Word",
    "microsoft word": "Word",
    "excel": "Excel",
    "эксель": "Excel",
    "microsoft excel": "Excel",
    "discord": "Discord",
    "дискорд": "Discord",
    "steam": "Steam",
    "стим": "Steam",
    "notepad": "Блокнот",
    "блокнот": "Блокнот",
    "калькулятор": "Калькулятор",
    "calculator": "Калькулятор",
    "проводник": "Проводник",
    "explorer": "Проводник",
    "file explorer": "Проводник",
    "файловый менеджер": "Проводник",
    "мир танков": "Мир танков",
    "танки": "Мир танков",
    "lesta game center": "Lesta Game Center",
    "lesta": "Lesta Game Center",
    "браузер": "Google Chrome",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "гугл хром": "Google Chrome",
    "opera": "Opera",
    "опера": "Opera",
    "блокнот": "Блокнот",
    "telegram": "Telegram",
    "телеграм": "Telegram",
}


def _clean(text: str) -> str:
    value = " ".join(str(text or "").strip().split())
    return value.strip(" .,!?;:«»\"'")


def _without_politeness(text: str) -> str:
    value = _clean(text).casefold().replace("ё", "е")
    value = re.sub(r"^(?:пожалуйста|please)\s+", "", value)
    value = re.sub(r"[\s,]+(?:пожалуйста|please)$", "", value)
    return value.strip()


def match_instant(text: str) -> InstantCommand | None:
    """Return a deterministic command for short common requests, else None."""
    raw = _clean(text)
    low = _without_politeness(raw)
    if not low:
        return None
    # Explicit Agent/operator prefixes always mean the full Agent.
    if low.startswith("!") or re.match(r"^(?:агент|скайдайв|skydive|agent|навыки|базовый|skills)\b", low):
        return None
    # Compound/conditional tasks need the planner.
    if re.search(r"\b(?:и|затем|потом|после|когда|пока|если)\s+(?:открой|нажми|найди|создай|напиши|сохрани|перейди|кликни|дождись|запусти)\b", low):
        return None

    # --- next YouTube video in the already-open user Chrome ----------------
    # No model call: the tool sends Shift+N / clicks Next in the current
    # Chrome YouTube window.  This avoids Agent's extra alt-tab/wait steps.
    if re.match(
        r"^(?:(?:включи|включить|открой|открыть|поставь|поставить|переключи|переключить|давай|дай)\s+)?"
        r"(?:мне\s+)?(?:следующее|следующий|следующ\w*|next)\s+(?:видео|ролик)"
        r"(?:\s+(?:на\s+|в\s+)?(?:ютубе?|youtube))?"
        r"(?:\s+в\s+(?:гугл\s+)?хроме)?[.!?]*$",
        low,
    ):
        return InstantCommand("youtube_next_video", {}, "Включить следующее видео в открытом YouTube")

    # --- «включи второе видео»: порядковый выбор в текущем списке YouTube --
    match = re.match(
        r"^(?:(?:включи|включить|открой|открыть|поставь|поставить|переключи|переключить|давай|дай|запусти|запустить)\s+)?"
        r"(?:мне\s+)?(?P<ord>втор\w*|2(?:-?(?:е|ое|ой|ый))?|трет\w*|3(?:-?(?:е|ье|ой|ий))?|"
        r"четверт\w*|4(?:-?(?:е|ое|ый|ой))?|пят\w*|5(?:-?(?:е|ое|ый|ой))?|"
        r"шест\w*|6(?:-?(?:е|ое|ой|ый))?|седьм\w*|7(?:-?(?:е|ое|ой|ый))?|"
        r"восьм\w*|8(?:-?(?:е|ое|ой|ый))?|девят\w*|9(?:-?(?:е|ое|ой|ый))?|"
        r"десят\w*|10(?:-?(?:е|ое|ой|ый))?)"
        r"\s+(?:видео|видио|ролик)"
        r"(?:\s+(?:на\s+|в\s+)?(?:ютубе?|youtube))?"
        r"(?:\s+в\s+(?:гугл\s+)?хроме)?[.!?]*$",
        low,
    )
    if match:
        token = match.group("ord")
        if token.startswith("втор") or token.startswith("2"):
            number = 2
        elif token.startswith("трет") or token.startswith("3"):
            number = 3
        elif token.startswith("четверт") or token.startswith("4"):
            number = 4
        elif token.startswith("пят") or token.startswith("5"):
            number = 5
        elif token.startswith("шест") or token.startswith("6"):
            number = 6
        elif token.startswith("седьм") or token.startswith("7"):
            number = 7
        elif token.startswith("восьм") or token.startswith("8"):
            number = 8
        elif token.startswith("девят") or token.startswith("9"):
            number = 9
        else:
            number = 10
        return InstantCommand(
            "youtube_video_by_index", {"index": number},
            f"Включить видео №{number} в текущем списке YouTube",
        )

    # --- scrolling -----------------------------------------------------
    match = re.match(
        r"^(?:прокрути|прокрутить|проскролль|проскроллить|скролл|scroll)\s*(вниз|вверх|down|up)?(?:\s+на\s+(\d+))?(?:\s+(\d+))?$",
        low,
    )
    if match and (match.group(1) or match.group(2) or match.group(3) or low.startswith(("scroll", "скролл"))):
        direction = (match.group(1) or "up" if low in {"scroll", "скролл"} else match.group(1) or "вниз")
        amount = int(match.group(2) or match.group(3) or 6)
        amount = max(1, min(amount, 30))
        delta = -amount if direction in {"вниз", "down"} else amount
        return InstantCommand("scroll", {"delta": delta}, f"Прокрутить {'вниз' if delta < 0 else 'вверх'} на {amount}")

    # --- explicit simple key combinations ------------------------------
    key_rules: list[tuple[str, str, str]] = [
        (r"^(?:нажми|нажать)\s+ctrl\s*\+\s*s$", "ctrl+s", "Нажать Ctrl+S"),
        (r"^(?:нажми|нажать)\s+ctrl\s*\+\s*z$", "ctrl+z", "Нажать Ctrl+Z"),
        (r"^(?:нажми|нажать)\s+ctrl\s*\+\s*y$", "ctrl+y", "Нажать Ctrl+Y"),
        (r"^(?:следующая|след вкладка|next)\s*(?:вкладка|tab)?$", "ctrl+tab", "Следующая вкладка"),
        (r"^(?:предыдущая|пред вкладка|previous)\s*(?:вкладка|tab)?$", "ctrl+shift+tab", "Предыдущая вкладка"),
        (r"^(?:нажми|нажать)\s+ctrl\s*\+\s*l$", "ctrl+l", "Нажать Ctrl+L"),
        (r"^(?:нажми|нажать)\s+ctrl\s*\+\s*t$", "ctrl+t", "Нажать Ctrl+T"),
        (r"^(?:нажми|нажать)\s+ctrl\s*\+\s*c$", "ctrl+c", "Нажать Ctrl+C"),
        (r"^(?:нажми|нажать)\s+ctrl\s*\+\s*v$", "ctrl+v", "Нажать Ctrl+V"),
        (r"^(?:нажми|нажать)\s+escape$", "esc", "Нажать Escape"),
        (r"^(?:нажми|нажать)\s+enter$", "enter", "Нажать Enter"),
    ]
    for pattern, key, summary in key_rules:
        if re.match(pattern, low):
            return InstantCommand("key", {"key": key}, summary)

    # --- direct UIA click by visible name and window ---------------------
    # "нажми кнопку Test UIA в окне UIA Probe Window"
    # "нажми на файл Alpha.txt в окне V3UiaTest"
    # This runs without any model call; if the element is not found or
    # policy needs confirmation, _run_instant returns None and the full
    # Agent handles it as before.
    match = re.match(
        r"^(?:нажми|нажать|кликни|кликнуть)\s+(?:на\s+)?"
        r"(?:(?:кнопку|файл|папку|пункт|элемент|строку|ссылку|иконку|вкладку)\s+)?"
        r"(.+?)\s+в\s+окне\s+(.+)$",
        raw, flags=re.IGNORECASE,
    )
    if match:
        name = _clean(match.group(1))
        window = _clean(match.group(2))
        if 1 <= len(name) <= 100 and 2 <= len(window) <= 120:
            return InstantCommand(
                "uia_click", {"name": name, "window": window},
                f"Нажать «{name}» в окне «{window}»",
            )

    # --- launch any installed Steam game ---------------------------------
    # "открой через Steam кс2" / "запусти Project Zomboid в Steam".  The
    # generic library lookup happens in _execute("steam_launch_game"); this
    # matcher only recognizes the explicit Steam wording.
    for pattern in (
        r"^(?:открой|открыть|запусти|запустить|включи|включить|поиграй|поиграть)\s+"
        r"(?:через\s+(?:стим(?:е)?|steam)|в\s+(?:стиме?|steam(?:е)?)|из\s+(?:стима?|steam(?:а)?))\s+(.+)$",
        r"^(?:открой|открыть|запусти|запустить|включи|включить|поиграй|поиграть)\s+"
        r"(.+?)\s+(?:через|из|в)\s+(?:стиме?|стима?|steam(?:е|а)?)$",
    ):
        match = re.match(pattern, low)
        if match:
            game_name = _clean(match.group(1))
            if 1 <= len(game_name) <= 100:
                return InstantCommand(
                    "steam_launch_game", {"name": game_name},
                    f"Запустить Steam-игру: {game_name}",
                )

    # --- open a known application --------------------------------------
    match = re.match(r"^(?:открой|открыть|запусти|запустить|включи|включить|open)\s+(.+)$", low)
    if match:
        candidate = _clean(match.group(1)).casefold().replace("ё", "е")
        app = _OPEN_APP_ALIASES.get(candidate)
        if app:
            return InstantCommand("open_app", {"name": app}, f"Открыть {app}")
        # Unknown "запусти <название>" — is it an installed Steam game?
        try:
            from .steam import find_installed_game

            if find_installed_game(candidate) is not None:
                return InstantCommand(
                    "steam_launch_game", {"name": candidate},
                    f"Запустить Steam-игру: {candidate}",
                )
        except Exception:
            pass

    # --- open a website / URL ------------------------------------------
    match = re.match(
        r"^(?:открой|открыть|перейди(?:\s+на)?|зайди(?:\s+на)?|open)\s+(?:сайт|страницу|сайт\s+в\s+браузере|website|url)?\s*(\S+)$",
        low,
    )
    if match:
        target = match.group(1).strip("<>")
        if target in {"ютуб", "youtube", "youtu.be"}:
            return InstantCommand("open_url", {"url": "https://www.youtube.com/"}, "Открыть YouTube")
        if target in {"вк", "vk", "вконтакте", "vk.com"}:
            return InstantCommand("open_url", {"url": "https://vk.com/"}, "Открыть VK")
        if re.match(r"^https?://\S+$", target) or re.match(r"^[\w-]+(?:\.[\w-]+)+(?:/\S*)?$", target):
            url = target if target.startswith(("http://", "https://")) else "https://" + target
            return InstantCommand("open_url", {"url": url}, f"Открыть сайт {url}")

    # --- web search ----------------------------------------------------
    patterns = [
        r"^(?:загугли|погугли)\s+(.+)$",
        r"^(?:найди|поищи|ищи)\s+в\s+(?:поиске|интернете)\s+(.+)$",
        r"^(?:найди|поищи|ищи)\s+в\s+(гугле|google|яндексе|yandex)\s+(.+)$",
        r"^(?:search|google)\s+(.+)$",
    ]
    for idx, pattern in enumerate(patterns):
        match = re.match(pattern, low)
        if match:
            if idx == 2:
                engine = "yandex" if match.group(1) in {"яндексе", "yandex"} else "google"
                query = match.group(2)
            else:
                engine = "yandex" if "яндекс" in low[:20] else "google"
                query = match.group(1)
            query = _clean(query)
            if query and len(query) <= 200:
                return InstantCommand("browser_search", {"query": query, "engine": engine}, f"Найти: {query}")

    return None
