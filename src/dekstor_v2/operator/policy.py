"""Safety classes for the V3 AI operator.

The model can only choose from skills registered here.  System commands
(shutdown/restart/lock/...) are deliberately absent: the model may recommend
them, but a deterministic system handler with user confirmation executes them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class ActionClass(IntEnum):
    READ = 0
    REVERSIBLE = 1
    CONFIRM = 2
    SYSTEM = 3
    FORBIDDEN = 4


# Skills exposed to the V3 operator.  System-power operations are not here.
SKILL_CLASSES: dict[str, ActionClass] = {
    "browser_search": ActionClass.REVERSIBLE,
    "web_search_open_first": ActionClass.REVERSIBLE,
    "browser_open_result": ActionClass.REVERSIBLE,
    "browser_open_url": ActionClass.REVERSIBLE,
    "youtube_first_video": ActionClass.REVERSIBLE,
    "youtube_next_video": ActionClass.REVERSIBLE,
    "discord_toggle_mic": ActionClass.REVERSIBLE,
    "discord_toggle_deafen": ActionClass.REVERSIBLE,
    "tanks_launch_play": ActionClass.REVERSIBLE,
    "vision_click": ActionClass.REVERSIBLE,
    "uia_click": ActionClass.REVERSIBLE,
    "type_text": ActionClass.REVERSIBLE,
    "press_key": ActionClass.REVERSIBLE,
    "open_app": ActionClass.REVERSIBLE,
    "save_file": ActionClass.REVERSIBLE,
    "wait_for_window": ActionClass.READ,
    "file_list": ActionClass.READ,
    "explorer_open": ActionClass.REVERSIBLE,
    "file_copy": ActionClass.REVERSIBLE,
    # The user explicitly asked (2026-12-22) to allow deleting files only
    # with a confirmation; the implementation moves them to the Recycle Bin.
    "file_delete": ActionClass.CONFIRM,
    "screenshot": ActionClass.READ,
    # Future/riskier skills must be listed as CONFIRM and implemented with a
    # confirmation callback; unknown actions are always FORBIDDEN.
    # User decision (2026-12-22): sending messages is part of the requested
    # scenarios and works without confirmation; truly irreversible actions
    # (payments, deletion, uninstall, shutdown…) are hard-forbidden below.
    "send_message": ActionClass.REVERSIBLE,
    "close_app": ActionClass.CONFIRM,
}

_SYSTEM_ACTIONS = {
    "shutdown", "restart", "reboot", "sleep", "hibernate", "lock", "logoff",
    "format", "shell", "terminal", "registry", "uac", "kill_process",
}
_FORBIDDEN_SKILLS = {"shell", "terminal", "registry", "uac", "format", "shutdown", "restart"}

_FORBIDDEN_CLICK_WORDS = (
    "удал", "формат", "оплат", "куп", "перевед", "установ", "обнов", "сброс",
    "очист", "drop", "delete", "remove", "buy", "pay", "shutdown", "format",
    "uninstall", "logout", "factory", "reset", "банк", "bank", "пароль", "password",
)
_RISKY_CLICK_WORDS = ("подтверд", "разреш", "заверш", "выключ")

_CHAT_WINDOW_WORDS = (
    "discord", "telegram", "whatsapp", "vk", "вконтакте", "messenger", "мессенджер",
    "outlook", "mail", "почт", "slack", "teams", "instagram", "instagram",
)

_DANGEROUS_KEYS = {
    # Saving (ctrl+s/ctrl+shift+s), undo/redo and window switching are normal
    # reversible work steps — real alpha.26 tests were blocked by confirmations
    # on Ctrl+S and Alt+Tab while saving a Word document.  Only closing/leaving
    # the app without saving still asks.
    "alt+f4", "ctrl+w", "ctrl+q", "ctrl+shift+w",
}
_FORBIDDEN_KEYS = {
    "win+r", "win+x", "win+l", "win+e", "ctrl+shift+esc", "ctrl+alt+delete",
    "ctrl+alt+del", "win+d", "win+s", "win+i",
}


def _looks_like_payment_card(text: str) -> bool:
    """Luhn-valid 13–19 digit card number in text (localdive-style guard)."""
    import re

    for match in re.finditer(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)", text or ""):
        digits = re.sub(r"\D", "", match.group(0))
        if not 13 <= len(digits) <= 19:
            continue
        total = 0
        parity = len(digits) % 2
        for index, digit in enumerate(digits):
            value = int(digit)
            if index % 2 == parity:
                value *= 2
                if value > 9:
                    value -= 9
            total += value
        if total % 10 == 0:
            return True
    return False


def _looks_like_private_key(text: str) -> bool:
    low = (text or "").lower()
    return "private key" in low and ("-----begin" in low or "mnemonic" in low or "seed phrase" in low)


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    action_class: ActionClass
    needs_confirmation: bool = False
    recommendation_only: bool = False
    reason: str = ""


def evaluate_operator_action(
    action: str, mode: str = "manage", *, description: str = "", window: str = ""
) -> PolicyDecision:
    """Decide whether the AI operator may execute ``action`` now."""
    name = (action or "").strip().casefold()
    if name in _SYSTEM_ACTIONS or name in _FORBIDDEN_SKILLS:
        return PolicyDecision(
            allowed=False,
            action_class=ActionClass.FORBIDDEN,
            reason="Системные/опасные действия выполняет только детерминированный обработчик с подтверждением.",
        )
    action_class = SKILL_CLASSES.get(name)
    if action_class is None:
        return PolicyDecision(
            allowed=False,
            action_class=ActionClass.FORBIDDEN,
            reason=f"Навык «{action}» не разрешён ИИ.",
        )
    if mode in {"dry_run", "guide"}:
        return PolicyDecision(
            allowed=False,
            action_class=action_class,
            reason="Режим предпросмотра (dry-run/guide): действия не выполняются.",
        )
    if action_class >= ActionClass.SYSTEM:
        return PolicyDecision(
            allowed=False,
            action_class=action_class,
            reason="Действие относится к системным и недоступно ИИ.",
        )
    low_description = (description or "").casefold()
    if name == "type_text":
        # A prompt-injected page or model must never type payment/private-key
        # material.  Real OpenSky/localdive projects enforce the same floor
        # in code, independent of what the model claims is allowed.
        if _looks_like_payment_card(low_description):
            return PolicyDecision(
                allowed=False,
                action_class=ActionClass.FORBIDDEN,
                reason="Текст похож на номер банковской карты — ИИ не вводит платёжные данные.",
            )
        if _looks_like_private_key(low_description):
            return PolicyDecision(
                allowed=False,
                action_class=ActionClass.FORBIDDEN,
                reason="Текст похож на приватный ключ/seed-фразу — ИИ не вводит секреты.",
            )
    if name == "press_key":
        key = low_description.strip()
        if key in _FORBIDDEN_KEYS:
            return PolicyDecision(
                allowed=False,
                action_class=ActionClass.FORBIDDEN,
                reason="Эта комбинация клавиш относится к системным/защищённым и запрещена ИИ.",
            )
        key_needs_confirm = key in _DANGEROUS_KEYS
        if key_needs_confirm:
            if mode == "recommend":
                return PolicyDecision(
                    allowed=False,
                    action_class=ActionClass.CONFIRM,
                    recommendation_only=True,
                    reason="Режим «Только рекомендации»: ИИ не выполняет действия.",
                )
            return PolicyDecision(
                allowed=True,
                action_class=ActionClass.CONFIRM,
                needs_confirmation=True,
                reason="Нажатие этой клавиши/комбинации требует подтверждения.",
            )
    if name in {"vision_click", "uia_click"}:
        # Discord mic/headphone toggle is a reversible, explicitly requested
        # action (and the profile/tool path is confirm-free).  Clicking the
        # mute/deafen icon was being treated as "выключить" → dangerous and
        # asked for confirmation.  Allow these icon clicks in manage mode.
        voice_toggle = any(
            word in low_description
            for word in ("микрофон", "microphone", "mute", "наушник", "deafen", "заглуш")
        )
        if voice_toggle and mode == "manage":
            return PolicyDecision(
                allowed=True,
                action_class=ActionClass.REVERSIBLE,
                reason="Обратимое переключение микрофона/наушников — без подтверждения.",
            )
        if any(word in low_description for word in _FORBIDDEN_CLICK_WORDS):
            return PolicyDecision(
                allowed=False,
                action_class=ActionClass.FORBIDDEN,
                reason="Необратимое действие (удаление/оплата/установка/сброс…) запрещено ИИ.",
            )
        if any(word in low_description for word in _RISKY_CLICK_WORDS):
            if mode == "recommend":
                return PolicyDecision(
                    allowed=False,
                    action_class=ActionClass.CONFIRM,
                    recommendation_only=True,
                    reason="Режим «Только рекомендации»: ИИ не выполняет действия.",
                )
            return PolicyDecision(
                allowed=True,
                action_class=ActionClass.CONFIRM,
                needs_confirmation=True,
                reason="Нажимаемый элемент выглядит опасным/необратимым — нужно подтверждение.",
            )
    if mode == "recommend":
        return PolicyDecision(
            allowed=False,
            action_class=action_class,
            recommendation_only=True,
            reason="Режим «Только рекомендации»: ИИ не выполняет действия.",
        )
    if action_class == ActionClass.CONFIRM:
        return PolicyDecision(
            allowed=True,
            action_class=action_class,
            needs_confirmation=True,
            reason="Требуется подтверждение пользователя.",
        )
    return PolicyDecision(allowed=True, action_class=action_class)
