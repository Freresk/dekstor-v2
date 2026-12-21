"""Offline intent parser for built-in Windows, app and website commands."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..core.command_policy import is_disruptive_action
from .normalizer import normalize, similarity_name

_OPEN = re.compile(r"^(?:открой|открыть|запусти|запустить|включи|включить)\s+(?:мне\s+)?(.+)$")
_SEARCH = re.compile(r"^(?:найди|поищи|search)\s+(?:в|на)\s+(.+?)\s+(.+)$")
_TYPE_INTO_SEARCH = re.compile(
    r"^(?:введи|введите|веди|увидеть|увиди|уведи|в\s*виде|вставь|напиши|набери|напечатай)"
    r"\s+(?:в|во)\s+(?:поисковик|поисковике|поиск|поиске|гугл|гугле|яндекс|яндексе|браузер|браузере)"
    r"\s+(.+)$"
)
_SEARCH_SIMPLE = re.compile(r"^(?:найди|поищи)\s+(.+)$")
_GOOGLE = re.compile(r"^(?:загугли|погугли|загуглить)\s+(.+)$")
_VOLUME = re.compile(r"^(?:громкость|звук)\s+(\d{1,3})\s*%?$")
_VOLUME_SET = re.compile(
    r"^(?:(?:сделай|сделать|установи|установить|поставь|поставить|выставь|задай|измени)\s+)?"
    r"(?:громкость|звук)\s+(?:на\s+)?(.+)$"
)
_VOLUME_UP_PERCENT = re.compile(
    r"^(?:(?:увеличь|прибавь|подними|повысь)\s+(?:громкость|звук|громче)\s+(?:на\s+)?|"
    r"сделай\s+громче\s+(?:на\s+)?)(.+)$"
)
_VOLUME_DOWN_PERCENT = re.compile(
    r"^(?:(?:уменьши|убавь|опусти|снизь)\s+(?:громкость|звук|тише)\s+(?:на\s+)?|"
    r"сделай\s+тише\s+(?:на\s+)?)(.+)$"
)

_RU_UNITS = {
    "ноль": 0, "один": 1, "два": 2, "три": 3, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
    "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14,
    "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18,
    "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "сорок": 40,
    "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80,
    "девяносто": 90,
}


def _parse_percentage(value: str) -> int | None:
    """Parse '40%', 'сорок', 'сорок пять процентов' into 0..100."""
    text = value.strip().casefold().replace("ё", "е")
    text = re.sub(r"\s*(?:%|процент(?:а|ов)?)$", "", text).strip()
    if text.isdigit():
        return int(text)
    words = text.split()
    if not words:
        return None
    total = 0
    for word in words:
        if word in _RU_UNITS:
            total += _RU_UNITS[word]
        elif word == "сто":
            total += 100
        else:
            return None
    return total
_KILL = re.compile(r"^(?:заверши|убей|закрой)\s+(?:процесс|программу)\s+(.+)$")
_FOLDER = re.compile(r"^(?:открой|открыть)\s+(?:папку|каталог|директорию)\s+(.+)$")
_STEAM_GAME = re.compile(r"^(?:запусти|открой|включи)\s+игру\s+(.+)$")
_MUSIC_NEXT = re.compile(
    r"^(?:следующ\w*|переключи\s+на\s+следующ\w*)\s+(?:трек|песн\w*|композиц\w*|музык\w*)$"
)
_MUSIC_PREV = re.compile(
    r"^(?:предыдущ\w*|переключи\s+на\s+предыдущ\w*)\s+(?:трек|песн\w*|композиц\w*|музык\w*)$"
)
_VIDEO_NEXT = re.compile(
    r"^(?:(?:включи|включить|открой|открыть|переключи(?:\s+на)?|нажми(?:\s+на)?(?:\s+кнопку)?)\s+)?"
    r"(?:следующ\w*\s+(?:видео|ролик\w*)|(?:видео|ролик\w*)\s+следующ\w*)$"
)
_VIDEO_PREV = re.compile(
    r"^(?:(?:включи|включить|открой|открыть|переключи(?:\s+на)?|нажми(?:\s+на)?(?:\s+кнопку)?)\s+)?"
    r"(?:предыдущ\w*\s+(?:видео|ролик\w*)|(?:видео|ролик\w*)\s+предыдущ\w*)$"
)
_CLOSE_WINDOW = re.compile(
    r"^(?:закрой|закрыть|закрывай)\s+(?:(?:текущее|активное|это|это\s+текущее)\s+)?"
    r"(?:окно|приложение|программу)$"
)
_CLOSE_TAB = re.compile(
    r"^(?:закрой|закрыть|закрывай)\s+(?:(?:текущую|активную|эту)\s+)?вкладку$"
)
_FILE_SEARCH_CONTENT = re.compile(
    r"^(?:найди|поищи)\s+(?:в файлах|в документах|файл с текстом)\s+(.+)$"
)
_FILE_SEARCH_NAME = re.compile(
    r"^(?:найди|поищи)\s+(?:файл|файлы|документ|документы)\s+(.+)$"
)
_FOCUS_WINDOW = re.compile(
    r"^(?:переключись|переключи|активируй|сфокусируйся)\s+(?:на\s+)?(?:окно\s+)?(.+)$"
)
_CLICK_CONTROL = re.compile(r"^нажми\s+(?:на\s+)?(?:кнопку\s+)?(.+)$")
_TYPE_VERBS = (
    r"(?:(?:в\s*)?(?:введи|введить|ввести|введете|введите|веди|виде|ввиде|"
    r"увидеть|увиди|уведи|уведить|види|феди|фей\s+види)|"
    r"вставь|вставить|напечатай|напечатать|впиши|вписать)"
)
_TYPE_PREFIX = r"^(?:(?:в\s+)?(?:свою|своей|своё|свое)\s+)?"
_TYPE_TEXT = re.compile(_TYPE_PREFIX + _TYPE_VERBS + r"\s+(?:текст\s+)?(.+)$")
_TYPE_TEXT_VOICE = re.compile(
    _TYPE_PREFIX + r"(?:" + _TYPE_VERBS + r"|напиши|написать|набери|набрать)"
    + r"\s+(?:текст\s+)?(.+)$"
)
# "введи текст привет и отправь" — strip the send request before capturing text.
_SEND_SUFFIX = re.compile(
    r"\s+(?:и\s+)?(?:отправь|отправить|нажми\s+(?:энтер|enter)|нажать\s+(?:энтер|enter))"
    r"(?:\s+\S+)*\s*$"
)


@dataclass(slots=True)
class BuiltinIntent:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    dangerous: bool = False
    confirmation: str = ""
    response: str = ""


def _site_match(candidate: str, sites: list[str]) -> str | None:
    candidate = candidate.strip()
    for site in sites:
        if similarity_name(candidate, site):
            return site
    return None


def _app_match(candidate: str, apps: list[str]) -> str | None:
    candidate = candidate.strip()
    for app in apps:
        if similarity_name(candidate, app):
            return app
    return None


def match_builtin(
    text: str,
    app_aliases: list[str] | None = None,
    site_aliases: list[str] | None = None,
    *,
    voice_command: bool = False,
) -> BuiltinIntent | None:
    """Return a local intent or ``None`` when the AI/fallback should handle it.

    ``voice_command`` enables loose ASR spellings such as «напиши привет» for
    typing; typed chat questions like «напиши стих» still go to the AI.
    """
    raw = normalize(text)
    if not raw:
        return None
    apps = app_aliases or []
    sites = site_aliases or []

    # --- System power and session -----------------------------------------
    if re.search(r"\b(?:выключи|отключи|заверши работу|выруби)\s+(?:компьютер|пк|ноутбук|систему|винду|windows)\b", raw):
        return BuiltinIntent(
            "system",
            {"operation": "shutdown"},
            dangerous=True,
            confirmation="Выключить компьютер? Несохранённые данные могут быть потеряны.",
        )
    if re.search(r"\bперезагрузи\s+(?:компьютер|пк|ноутбук|систему)\b", raw) or raw in {
        "перезагрузка",
        "перезагрузи",
    }:
        return BuiltinIntent(
            "system",
            {"operation": "restart"},
            dangerous=True,
            confirmation="Перезагрузить компьютер?",
        )
    if re.search(r"\b(?:спящий режим|усыпи|сон)\b", raw) and "компьютер" in raw or raw in {"спящий режим", "усни"}:
        return BuiltinIntent("system", {"operation": "sleep"}, dangerous=True, confirmation="Перевести компьютер в спящий режим?")
    if "гибернац" in raw:
        return BuiltinIntent("system", {"operation": "hibernate"}, dangerous=True, confirmation="Перевести компьютер в гибернацию?")
    if re.search(r"\bзаблокируй\s+(?:компьютер|пк|экран|сеанс)\b", raw) or raw in {"блокировка", "заблокируй"}:
        return BuiltinIntent("system", {"operation": "lock"}, dangerous=True, confirmation="Заблокировать рабочую станцию?")
    if "диспетчер задач" in raw or "task manager" in raw:
        return BuiltinIntent("system", {"operation": "task_manager"})
    if "очисти корзину" in raw or "очистить корзину" in raw:
        return BuiltinIntent(
            "system",
            {"operation": "empty_recycle_bin"},
            dangerous=True,
            confirmation="Очистить корзину без возможности восстановления?",
        )
    if re.search(r"\bвыключи\s+монитор\b", raw):
        return BuiltinIntent("system", {"operation": "monitor_off"})
    if "панель управления" in raw:
        return BuiltinIntent("system", {"operation": "control_panel"})
    if re.search(r"\b(?:параметры|настройки)\s+windows\b", raw) or "ms-settings" in raw:
        return BuiltinIntent("system", {"operation": "settings", "uri": "ms-settings:"})
    if re.search(r"\bоткрой\s+параметры\b", raw):
        return BuiltinIntent("system", {"operation": "settings", "uri": "ms-settings:"})
    if re.search(r"\bоткрой\s+проводник\b", raw):
        return BuiltinIntent("system", {"operation": "explorer"})
    if "покажи процессы" in raw or "список процессов" in raw:
        return BuiltinIntent("system", {"operation": "processes"})
    match = _KILL.match(raw)
    if match:
        process = match.group(1).strip()
        return BuiltinIntent(
            "system",
            {"operation": "kill_process", "name": process},
            dangerous=True,
            confirmation=f"Завершить процесс «{process}»?",
        )
    folder = _FOLDER.match(raw)
    if folder:
        return BuiltinIntent("system", {"operation": "explorer", "path": folder.group(1).strip()})
    if "скриншот" in raw or "снимок экрана" in raw:
        mode = "window" if "окн" in raw else "screen"
        return BuiltinIntent("system", {"operation": "screenshot", "mode": mode})
    up_percent = _VOLUME_UP_PERCENT.match(raw)
    up_value = _parse_percentage(up_percent.group(1)) if up_percent else None
    if up_value is not None:
        return BuiltinIntent(
            "system",
            {"operation": "volume_step", "delta": min(100, up_value) / 100},
        )
    down_percent = _VOLUME_DOWN_PERCENT.match(raw)
    down_value = _parse_percentage(down_percent.group(1)) if down_percent else None
    if down_value is not None:
        return BuiltinIntent(
            "system",
            {"operation": "volume_step", "delta": -min(100, down_value) / 100},
        )
    if re.search(r"\b(?:громче|прибавь звук|увеличь громкость)\b", raw):
        return BuiltinIntent("system", {"operation": "volume_step", "delta": 0.1})
    if re.search(r"\b(?:тише|убавь звук|уменьши громкость)\b", raw):
        return BuiltinIntent("system", {"operation": "volume_step", "delta": -0.1})
    if re.search(r"\b(?:выключи|отключи)\s+звук\b", raw) or "мьют" in raw:
        return BuiltinIntent("system", {"operation": "mute", "muted": True})
    if re.search(r"\b(?:включи)\s+звук\b", raw) or "размьють" in raw:
        return BuiltinIntent("system", {"operation": "mute", "muted": False})
    volume = _VOLUME_SET.match(raw) or _VOLUME.match(raw)
    if volume:
        volume_value = _parse_percentage(volume.group(1))
        if volume_value is not None:
            return BuiltinIntent(
                "system",
                {"operation": "volume_set", "value": min(100, volume_value) / 100},
            )

    # --- Time, help, stop ---------------------------------------------------
    if raw in {"который час", "сколько времени", "какое время"}:
        return BuiltinIntent("time")
    if raw in {"что ты умеешь", "помощь", "помоги", "список команд", "какие команды"}:
        return BuiltinIntent("help")
    if raw in {"стоп", "замолчи", "хватит говорить", "остановись"}:
        return BuiltinIntent("stop_tts")
    if raw in {"открой настройки", "настройки"}:
        return BuiltinIntent("app_settings")

    # --- Search ------------------------------------------------------------
    content_search = _FILE_SEARCH_CONTENT.match(raw)
    if content_search:
        return BuiltinIntent(
            "file_search",
            {"mode": "content", "query": content_search.group(1).strip()},
        )
    name_search = _FILE_SEARCH_NAME.match(raw)
    if name_search:
        return BuiltinIntent(
            "file_search",
            {"mode": "name", "query": name_search.group(1).strip()},
        )
    google = _GOOGLE.match(raw)
    if google:
        return BuiltinIntent("search", {"site": "Google", "query": google.group(1).strip()})
    search = _SEARCH.match(raw)
    if search:
        site_word = search.group(1).strip()
        query = search.group(2).strip()
        # "найди в поиске X" — "поиске" is not part of the query.
        if site_word in {
            "поиске", "поиск", "поисковике", "поисковик", "интернете", "сети", "вебе",
        }:
            return BuiltinIntent("search", {"site": "Google", "query": query})
        site = _site_match(site_word, sites)
        if site:
            return BuiltinIntent("search", {"site": site, "query": query})
        return BuiltinIntent("search", {"site": "Google", "query": f"{site_word} {query}".strip()})
    simple = _SEARCH_SIMPLE.match(raw)
    if simple:
        simple_query = simple.group(1).strip()
        # ASR may drop "в": "найди поиске доктор дум".
        simple_query = re.sub(
            r"^(?:в\s+)?(?:поиске|поиск|поисковике|поисковик|гугле|гугл|яндексе|яндекс|интернете|сети|вебе)\s+",
            "",
            simple_query,
        ).strip()
        return BuiltinIntent("search", {"site": "Google", "query": simple_query})

    # --- Steam game and media ----------------------------------------------
    steam_game = _STEAM_GAME.match(raw)
    if steam_game:
        game = steam_game.group(1).strip()
        if game.isdigit():
            return BuiltinIntent("app_action", {"app": "steam", "action": "run_game", "app_id": game})
        return BuiltinIntent("app_action", {"app": "steam", "action": "search_game", "query": game})
    if raw in {"что играет", "какой трек", "что за трек", "текущий трек", "что сейчас играет"}:
        return BuiltinIntent("app_action", {"app": "yandex_music", "action": "status"})
    if _MUSIC_NEXT.match(raw):
        return BuiltinIntent("app_action", {"app": "yandex_music", "action": "next"})
    if _MUSIC_PREV.match(raw):
        return BuiltinIntent("app_action", {"app": "yandex_music", "action": "previous"})
    if raw in {"пауза", "поставь на паузу", "приостанови музыку", "останови музыку"}:
        return BuiltinIntent("app_action", {"app": "yandex_music", "action": "play_pause"})
    if raw in {"продолжи", "продолжи музыку", "играй", "играй музыку", "воспроизведи"}:
        return BuiltinIntent("app_action", {"app": "yandex_music", "action": "play_pause"})
    if re.search(r"\b(?:яндекс\s*музык\w*|yandex\s*music|музык\w*)\b", raw):
        if any(word in raw for word in ("пауза", "паузу", "продолжи", "стоп", "останови", "играй", "играть")):
            return BuiltinIntent("app_action", {"app": "yandex_music", "action": "play_pause"})
        if any(word in raw for word in ("включи", "поставь", "запусти")):
            return BuiltinIntent("app_action", {"app": "yandex_music", "action": "open_and_play"})
    if re.search(r"\b(?:discord|дискорд)\b", raw) and ("замьють" in raw or "выключи микрофон" in raw):
        return BuiltinIntent("app_action", {"app": "discord", "action": "mute"})
    if re.search(r"\b(?:discord|дискорд)\b", raw) and "звук" in raw:
        return BuiltinIntent("app_action", {"app": "discord", "action": "deafen"})
    if re.search(r"\b(?:obs|обс)\b", raw) and ("запись" in raw or "записать" in raw):
        action = "stop_recording" if any(word in raw for word in ("останови", "стоп", "заверши")) else "start_recording"
        return BuiltinIntent("app_action", {"app": "obs", "action": action})

    # --- Windows UI Automation ---------------------------------------------
    if raw in {"какое окно активно", "активное окно", "что за окно"}:
        return BuiltinIntent("automation", {"action": "active"})
    if raw in {"прочитай окно", "что в окне", "прочитай текст окна"}:
        return BuiltinIntent("automation", {"action": "read"})
    # Video navigation and closing windows are handled before focus-window
    # matching: "переключи на следующее видео" must not become "focus window".
    if _VIDEO_NEXT.match(raw):
        return BuiltinIntent("automation", {"action": "click", "name": "следующее видео"})
    if _VIDEO_PREV.match(raw):
        return BuiltinIntent("automation", {"action": "click", "name": "предыдущее видео"})
    if _CLOSE_TAB.match(raw):
        return BuiltinIntent(
            "automation",
            {"action": "click", "name": "закрыть вкладку"},
            dangerous=True,
            confirmation="Закрыть текущую вкладку?",
        )
    if _CLOSE_WINDOW.match(raw):
        return BuiltinIntent(
            "automation",
            {"action": "click", "name": "закрыть окно"},
            dangerous=True,
            confirmation="Закрыть активное окно? Несохранённые данные могут быть потеряны.",
        )
    focus = _FOCUS_WINDOW.match(raw)
    if focus:
        return BuiltinIntent("automation", {"action": "focus", "title": focus.group(1).strip()})
    click = _CLICK_CONTROL.match(raw)
    if click:
        click_name = click.group(1).strip()
        disruptive = is_disruptive_action(click_name)
        return BuiltinIntent(
            "automation",
            {"action": "click", "name": click_name},
            dangerous=disruptive,
            confirmation=(
                f"Нажать элемент «{click_name}»? Это может закрыть окно или изменить систему."
                if disruptive
                else ""
            ),
        )
    into_search = _TYPE_INTO_SEARCH.match(raw)
    if into_search:
        return BuiltinIntent("search", {"site": "Google", "query": into_search.group(1).strip()})

    send_requested = bool(_SEND_SUFFIX.search(raw))
    typed_source = _SEND_SUFFIX.sub("", raw).strip()
    typed = (_TYPE_TEXT_VOICE if voice_command else _TYPE_TEXT).match(typed_source)
    typed_value = typed.group(1).strip() if typed else ""
    if typed_value.casefold() == "текст":
        # "уведи текст и отправь" — the ASR lost the actual text; do not type
        # the literal word «текст».
        typed = None
    if typed:
        return BuiltinIntent(
            "automation",
            {
                "action": "type",
                "text": typed_value,
                "send": send_requested,
            },
            dangerous=False,
        )

    # --- Open app or site ---------------------------------------------------
    opened = _OPEN.match(raw)
    if opened:
        candidate = opened.group(1).strip()
        candidate = re.sub(r"^(?:сайт|страницу|вкладку|приложение|программу)\s+", "", candidate).strip()
        app = _app_match(candidate, apps)
        if app:
            return BuiltinIntent("run_app", {"name": app})
        site = _site_match(candidate, sites)
        if site:
            return BuiltinIntent("site", {"name": site})
        if candidate.startswith(("http://", "https://")):
            return BuiltinIntent("url", {"url": candidate})
        # Desktop shortcuts (Roblox, games, utilities) often have no entry in
        # KnownApps.  Matching them here lets "открой роблокс" open the icon.
        try:
            from ..integrations.system.desktop import DesktopShortcutService

            if DesktopShortcutService().find(candidate) is not None:
                return BuiltinIntent("run_app", {"name": candidate})
        except Exception:
            pass
        # Unknown app/site: let the AI explain instead of launching arbitrary text.
        return None

    return None
