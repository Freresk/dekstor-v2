"""Planning helpers for the V3 operator.

The planner receives one user goal and returns one high-level skill call.
Known V3 skills encapsulate multi-step UI/web work, so a compound request such
as «найди X и открой первый сайт» needs one model call, not one per click.
"""

from __future__ import annotations

import json
import re
from typing import Any

PLAN_ACTIONS = {
    "sequence",
    "open_app",
    "close_app",
    "steam_launch_game",
    "browser_search",
    "web_search_open_first",
    "browser_open_result",
    "browser_open_url",
    "youtube_first_video",
    "youtube_next_video",
    "discord_toggle_mic",
    "discord_toggle_deafen",
    "tanks_launch_play",
    "vision_click",
    "type_text",
    "press_key",
    "clarify",
    "chat",
    "unsupported",
}

SKILLS_PROMPT = """Доступные навыки (выбери РОВНО один):
0. sequence {"steps": [{"action": "open_app", "args": {"name": "Word"}}, {"action": "press_key", "args": {"key": "ctrl+n", "window": "Word"}}, {"action": "type_text", "args": {"text": "...", "window": "Word"}}]} — выполнить несколько шагов по порядку (до 6). Используй для явных многошаговых задач: Word/Excel (открыть → создать документ → ввести текст), браузер + клик и т.п. В steps нельзя вкладывать sequence/clarify/chat/unsupported.
1. web_search_open_first {"query": "...", "engine": "google|yandex"} — найти в поиске и открыть ПЕРВЫЙ органический результат. Используй для «найди в поиске X и открой первый сайт/ссылку».
2. browser_search {"query": "...", "engine": "google|yandex"} — просто открыть результаты поиска, ничего не нажимая.
3. browser_open_result {"index": 1..10} — открыть N-й органический результат на УЖЕ открытой странице выдачи. Используй для «открой третью ссылку/второй результат».
4. browser_open_url {"url": "https://..."} — открыть конкретный URL в управляемом браузере.
5. youtube_first_video {} — открыть первое видео на главной YouTube.
6. youtube_next_video {} — нажать «Следующее видео» в уже открытом ролике YouTube.
7. discord_toggle_mic {"state": "off|on|toggle"} — выключить/включить/переключить микрофон в Discord.
8. discord_toggle_deafen {"state": "off|on|toggle"} — выключить/включить/переключить наушники (deafen) в Discord.
9. tanks_launch_play {} — запустить «Мир танков» / Lesta Game Center и нажать кнопку «Играть».
10. vision_click {"description": "...", "window": "...", "double": false} — найти на скриншоте окна видимый элемент (иконку, кнопку, поле) и нажать его. Используй для произвольных приложений/игр, когда нет специализированного навыка: например, «нажми иконку микрофона в Discord», «нажми кнопку Настройки в приложении». window — часть заголовка окна; если не уверен — оставь пустым (активное окно). double=true — двойной клик (например, плитка «Новый документ» Word или «Пустая книга» Excel на стартовом экране). Не используй для выключения ПК, банков, паролей, удаления файлов и других опасных действий.
11. type_text {"text": "...", "window": "..."} — ввести текст в сфокусированное поле/документ указанного окна (Word, Excel, Блокнот и т.п.), без нажатия Enter. Для Word/Excel после открытия пустого документа можно ввести текст. Не используй для паролей и переписки без необходимости; в окнах переписки policy потребует подтверждение.
12. press_key {"key": "enter|esc|tab|ctrl+s|alt+f4|...", "window": "..."} — нажать клавишу или комбинацию в окне. Enter после выбора плитки шаблона Word/Excel; Esc — закрыть меню/диалог. Опасные/системные комбинации (alt+f4, ctrl+s, win+r и т.п.) требуют подтверждения или запрещены.
13. open_app {"name": "Word|Excel|Блокнот|..."} — открыть приложение по имени/ярлыку и дождаться окна. Для Word/Excel используй open_app → press_key ctrl+n (или vision_click плитки) → type_text.
14. close_app {"name": "Word|Excel|..."} — закрыть окно приложения. Требует подтверждения пользователя; при несохранённых изменениях Word/Excel покажет свой диалог сохранения.
15. clarify {"question": "..."} — задать уточняющий вопрос, если запрос непонятен или неоднозначен.
16. chat {"answer": "..."} — коротко ответить, если пользователь просто задал вопрос, а не просил действие.
17. unsupported {"reason": "..."} — если навыка пока нет или действие опасно/запрещено.

Правила:
- Отвечай ТОЛЬКО валидным JSON-объектом без markdown и пояснений: {"action": "...", "args": {...}}.
- Не выдумывай поисковый запрос: бери его из слов пользователя. «доктор дум lordfilm» — это запрос целиком.
- Если пользователь просит ТОЛЬКО «найди в поиске X» / «загугли X» (без «открой первый сайт/ссылку»), выбирай browser_search — страница выдачи должна остаться открытой, чтобы следующая команда «открой третью ссылку» могла с ней работать. web_search_open_first — только когда пользователь явно просит открыть первый сайт/результат/ссылку.
- «включи/выключи первое видео» = youtube_first_video; «следующее» = youtube_next_video.
- «выключи микрофон» = discord_toggle_mic state=off; «включи» = state=on; «переключи» = toggle.
- «запусти танки и нажми кнопку играть» = tanks_launch_play.
- «запусти/открой через Steam <игра>» = steam_launch_game {"name": "<название игры>"}; инструмент сам читает установленные игры Steam и запускает по AppID. Не открывай Steam и не ищи игру глазами.
- Для видимых кнопок/иконок в произвольных окнах используй vision_click с точным описанием и, желательно, window (часть заголовка). Например: {"action":"vision_click","args":{"description":"иконка микрофона в левом нижнем углу","window":"Discord"}}. Это медленнее DOM/навыков, поэтому не выбирай vision_click, если подходит специализированный навык.
- Для ввода текста в Word/Excel/Блокнот используй type_text {"text":"...","window":"Word"} (или "Excel"). Для Word/Excel это работает после того, как открыт пустой документ; если нужно сначала нажать «Пустой документ»/«Пустая книга», сначала верни vision_click.
- Для плиток шаблонов Word/Excel используй vision_click с double=true: {"action":"vision_click","args":{"description":"плитка Новый документ","window":"Word","double":true}}.
- Если после выбора плитки Word/Excel документ не открылся, нажми Enter: {"action":"press_key","args":{"key":"enter","window":"Word"}}.
- Если описание элемента содержит опасное действие (удалить, отправить, оплатить, выключить, подтвердить, установить) — policy потребует подтверждение пользователя; не обходи это.
- Ты не выполняешь выключение/перезагрузку/форматирование и другие системные/опасные действия: для них верни unsupported или clarify.
- Для явных многошаговых задач Word/Excel используй sequence. Пример «открой Word, создай новый документ и напиши привет»: {"action":"sequence","args":{"steps":[{"action":"open_app","args":{"name":"Word"}},{"action":"press_key","args":{"key":"ctrl+n","window":"Word"}},{"action":"type_text","args":{"text":"привет","window":"Word"}}]}}. Если Ctrl+N не сработал, допустим vision_click с double=true по плитке «Новый документ». Не добавляй закрытие/сохранение без просьбы.
- Если задача многошаговая и не покрывается sequence/одним навыком — верни unsupported с причиной.
- Контекст: управляемый браузер Chrome с отдельным профилем; он не трогает основной Chrome.
"""


class PlanError(ValueError):
    pass


def build_planner_messages(
    goal: str,
    *,
    context: str = "",
    history: list[str] | None = None,
) -> list[dict[str, str]]:
    system = (
        "Ты — планировщик ИИ-оператора Dekstor V3. Ты выбираешь один высокоуровневый навык "
        "для выполнения задачи пользователя.\n\n" + SKILLS_PROMPT
    )
    parts = [f"Задача пользователя: {goal.strip()}"]
    if context.strip():
        parts.append("Контекст:\n" + context.strip())
    if history:
        parts.append("Уже выполненные шаги:\n" + "\n".join(history[-8:]))
    parts.append('Ответь только JSON: {"action": "...", "args": {...}}')
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def parse_plan(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        raise PlanError("Пустой ответ планировщика.")
    # Strip common code fences / surrounding prose.
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start : end + 1])
    data: Any = None
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            break
        except Exception:
            continue
    if not isinstance(data, dict):
        raise PlanError("Планировщик вернул не JSON-объект.")
    action = str(data.get("action") or "").strip()
    if action not in PLAN_ACTIONS:
        raise PlanError(f"Неизвестное действие планировщика: «{action or 'пусто'}».")
    args = data.get("args")
    if not isinstance(args, dict):
        args = {}
    if action == "sequence":
        steps = args.get("steps") if args.get("steps") is not None else data.get("steps")
        if not isinstance(steps, list) or not steps:
            raise PlanError("sequence требует непустой список steps.")
        if len(steps) > 6:
            raise PlanError("sequence: максимум 6 шагов.")
        normalized: list[dict[str, Any]] = []
        for item in steps:
            if not isinstance(item, dict):
                raise PlanError("sequence: шаг должен быть объектом.")
            step_action = str(item.get("action") or "").strip()
            if step_action not in PLAN_ACTIONS or step_action in {
                "sequence", "clarify", "chat", "unsupported"
            }:
                raise PlanError(f"sequence: недопустимый шаг «{step_action}».")
            step_args = item.get("args")
            if not isinstance(step_args, dict):
                step_args = {}
            normalized.append({"action": step_action, "args": step_args})
        args = {"steps": normalized}
    return {"action": action, "args": args}


_ORDINALS: list[tuple[str, int]] = [
    (r"перв\w*", 1),
    (r"втор\w*", 2),
    (r"трет\w*", 3),
    (r"четверт\w*", 4),
    (r"пят\w*", 5),
    (r"шест\w*", 6),
    (r"седьм\w*", 7),
    (r"восьм\w*", 8),
    (r"девят\w*", 9),
    (r"десят\w*", 10),
]


def _extract_query(goal: str) -> str:
    text = goal.strip()
    text = re.sub(r"^(?:декстер|декстор|dextor|dektor)[,\s]+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:пожалуйста[,\s]+)", "", text, flags=re.IGNORECASE)
    # Cut off a following "и открой ..." instruction (but not the query itself).
    text = re.split(r"\s+(?:и\s+)?(?:открой|нажми|включи|запусти)\b", text, maxsplit=1, flags=re.IGNORECASE)[0]
    text = re.sub(r"\s+в\s+(?:интернете|поиске|гугле|яндексе)\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:найди|загугли|поищи|search|найти)\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:в\s+поиске|в\s+интернете)\s*", "", text, flags=re.IGNORECASE)
    text = text.strip(" \t\n\r\"'«».,!?")
    # If the remaining phrase starts with "в поиске" after stripping "найди", fix it.
    text = re.sub(r"^(?:в\s+поиске|в\s+интернете)\s*", "", text, flags=re.IGNORECASE).strip()
    return text.strip()


def fallback_plan(goal: str) -> dict[str, Any] | None:
    """Deterministic fallback for canonical V3 skills.

    Used only when the selected AI provider's plan cannot be parsed; it never
    calls another provider.  No system/unsafe commands are produced here.
    """
    text = (goal or "").strip()
    low = text.casefold().replace("ё", "е")
    if not low:
        return None
    if "танк" in low and any(k in low for k in ("запуст", "открой", "нажми", "играть", "включ")):
        return {"action": "tanks_launch_play", "args": {}}
    if ("дискорд" in low or "discord" in low) and ("микрофон" in low or "мик" in low or "mute" in low):
        state = "toggle"
        if any(k in low for k in ("выключ", "отключ", "замьють", "замуть", "mute")):
            state = "off"
        elif any(k in low for k in ("включ", "unmute")):
            state = "on"
        return {"action": "discord_toggle_mic", "args": {"state": state}}
    if ("дискорд" in low or "discord" in low) and any(k in low for k in ("наушник", "звук", "deafen")):
        state = "toggle"
        if any(k in low for k in ("выключ", "отключ")):
            state = "off"
        elif any(k in low for k in ("включ",)):
            state = "on"
        return {"action": "discord_toggle_deafen", "args": {"state": state}}
    if "следующ" in low and "видео" in low:
        return {"action": "youtube_next_video", "args": {}}
    if any(k in low for k in ("первое видео", "первый ролик", "включи видео")) and not any(
        k in low for k in ("ссылк", "сайт", "результат", "поиск")
    ):
        return {"action": "youtube_first_video", "args": {}}
    if any(k in low for k in ("найди", "загугли", "поищи", "поиск")) and "открой" in low and (
        "первый сайт" in low or "первую ссылку" in low or "первый результат" in low
        or "первую ссылк" in low
    ):
        query = _extract_query(text)
        if query:
            return {"action": "web_search_open_first", "args": {"query": query}}
    # "открой третью ссылку / второй результат" on the current results page.
    for pattern, number in _ORDINALS:
        if re.search(pattern + r"\s+(?:ссылк|результат|сайт|пункт)", low):
            return {"action": "browser_open_result", "args": {"index": number}}
    if any(k in low for k in ("найди", "загугли", "поищи", "поиск")):
        query = _extract_query(text)
        if query:
            return {"action": "browser_search", "args": {"query": query}}
    return None


def action_description(action: str, args: dict[str, Any]) -> str:
    if action == "sequence":
        steps = args.get("steps") or []
        if isinstance(steps, list):
            return "последовательно: " + "; ".join(
                action_description(str(s.get("action") or ""), dict(s.get("args") or {}))
                for s in steps
                if isinstance(s, dict)
            )
        return "последовательность шагов"
    if action == "open_app":
        return f"открыть приложение «{args.get('name', '')}»"
    if action == "close_app":
        return f"закрыть приложение «{args.get('name', '')}»"
    if action == "browser_search":
        return f"открыть поиск: {args.get('query', '')}"
    if action == "web_search_open_first":
        return f"найти «{args.get('query', '')}» и открыть первый результат"
    if action == "browser_open_result":
        return f"открыть результат №{args.get('index', '?')}"
    if action == "browser_open_url":
        return f"открыть {args.get('url', '')}"
    if action == "youtube_first_video":
        return "открыть первое видео на YouTube"
    if action == "youtube_next_video":
        return "включить следующее видео на YouTube"
    if action == "discord_toggle_mic":
        return f"переключить микрофон Discord ({args.get('state', 'toggle')})"
    if action == "discord_toggle_deafen":
        return f"переключить наушники Discord ({args.get('state', 'toggle')})"
    if action == "tanks_launch_play":
        return "запустить «Мир танков» и нажать «Играть»"
    if action == "vision_click":
        return f"найти и нажать «{args.get('description', '')}»"
    if action == "type_text":
        return f"ввести текст в «{args.get('window', 'активное окно')}»"
    if action == "press_key":
        return f"нажать {args.get('key', '?')} в «{args.get('window', 'активном окне')}»"
    if action == "clarify":
        return f"уточнить: {args.get('question', '')}"
    if action == "chat":
        return f"ответить: {args.get('answer', '')}"
    if action == "unsupported":
        return f"не поддерживается: {args.get('reason', '')}"
    return action
