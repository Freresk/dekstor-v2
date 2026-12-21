"""Route V3 voice/remote commands between fast built-ins and the AI operator.

Universal system/session commands stay on the deterministic fast path.  Search,
app-specific tasks (Discord, Tanks, YouTube, result ordinals) and everything
the local parser does not recognise go to the V3 operator.
"""

from __future__ import annotations

import re
from typing import Any


def _has_discord_action(low: str) -> bool:
    if "микрофон" in low and any(k in low for k in ("выключ", "включ", "отключ", "переключ", "замьють", "замуть", "mute", "unmute")):
        return True
    if ("дискорд" in low or "discord" in low) and any(k in low for k in ("микрофон", "наушник", "deafen", "mute")):
        return True
    if ("дискорд" in low or "discord" in low) and "звук" in low and any(k in low for k in ("выключ", "включ", "отключ")):
        return True
    return False


def _has_tanks_action(low: str) -> bool:
    if not any(k in low for k in ("танк", "мир танков", "lesta", "tanki")):
        return False
    return any(k in low for k in ("запуст", "открой", "нажми", "играть", "играй", "включ"))


def _has_youtube_action(low: str) -> bool:
    if "следующ" in low and "видео" in low:
        return True
    if any(k in low for k in ("первое видео", "первый ролик", "первое вид", "включи видео", "включи ролик")):
        return True
    if any(k in low for k in ("ютуб", "youtube")) and any(k in low for k in ("видео", "ролик", "лайк", "подписк", "канал", "ссылк")):
        return True
    return False


def _has_result_action(low: str) -> bool:
    if any(k in low for k in ("первый сайт", "первую ссылку", "первый результат")):
        return True
    if re.search(r"(?:перв|втор|трет|четверт|пят|шест|седьм|восьм|девят|десят)\w*\s+(?:ссылк|результат|сайт|пункт)", low):
        return True
    return False


def operator_hint(text: str) -> bool:
    low = (text or "").casefold().replace("ё", "е")
    if not low:
        return False
    # Skydive-style continuous desktop agent: "агент ...", "скайдайв ...",
    # "skydive ..." always goes to the V3 operator (never the legacy parser).
    if re.match(r"^\s*!?\s*(?:агент|скайдайв|skydive|agent)\b", low):
        return True
    if _has_discord_action(low) or _has_tanks_action(low) or _has_youtube_action(low) or _has_result_action(low):
        return True
    # All web search goes through the managed Dekstor browser in V3 so that a
    # following "открой третью ссылку" sees the same results page.
    if any(k in low for k in ("найди", "загугли", "поищи")) or re.search(r"\bпоиск\b", low):
        return True
    if "ссылк" in low and any(k in low for k in ("открой", "нажми", "перейди")):
        return True
    if "видео" in low and any(k in low for k in ("включ", "открой", "поставь", "следующ")):
        return True
    return False


def should_use_operator(cleaned_text: str, intent: Any) -> bool:
    """Decide whether a command should go to the V3 operator."""
    if operator_hint(cleaned_text):
        return True
    if intent is None:
        return True
    name = str(getattr(intent, "name", "") or "")
    if name == "search":
        return True
    if name == "automation":
        # V3: generic click/type belong to the operator, so they use cloud/local
        # vision and the policy engine instead of the old local-only automation
        # path. (Real user testing: "нажми на плитку..." was swallowed by the
        # legacy parser.)  Window management (active/read/focus) and closing a
        # window/tab remain fast deterministic built-ins.
        action = str(getattr(intent, "args", {}).get("action", "") or "")
        if action in {"click", "type"}:
            click_name = str(getattr(intent, "args", {}).get("name", "") or "").casefold()
            if action == "click" and click_name in {"закрыть окно", "закрыть вкладку"}:
                return False
            return True
        return False
    if name == "app_action":
        # Media hotkeys (music play/next etc.) remain on the fast local path.
        return False
    # system, time, help, stop_tts, app_settings, run_app, site, url are fast.
    return False
