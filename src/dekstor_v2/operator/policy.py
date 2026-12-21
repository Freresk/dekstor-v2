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
    "screenshot": ActionClass.READ,
    # Future/riskier skills must be listed as CONFIRM and implemented with a
    # confirmation callback; unknown actions are always FORBIDDEN.
    "send_message": ActionClass.CONFIRM,
    "close_app": ActionClass.CONFIRM,
}

_SYSTEM_ACTIONS = {
    "shutdown", "restart", "reboot", "sleep", "hibernate", "lock", "logoff",
    "format", "shell", "terminal", "registry", "uac", "kill_process",
}
_FORBIDDEN_SKILLS = {"shell", "terminal", "registry", "uac", "format", "shutdown", "restart"}

_RISKY_CLICK_WORDS = (
    "удал", "формат", "выключ", "заверш", "закрой", "закрыть", "отправ", "купить",
    "оплат", "перевед", "подтверд", "разреш", "установ", "обнов", "выход", "сброс",
    "очист", "drop", "delete", "remove", "send", "buy", "pay", "shutdown", "format",
    "confirm", "uninstall", "close", "exit", "logout", "factory", "reset",
)


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    action_class: ActionClass
    needs_confirmation: bool = False
    recommendation_only: bool = False
    reason: str = ""


def evaluate_operator_action(
    action: str, mode: str = "manage", *, description: str = ""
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
    if action_class >= ActionClass.SYSTEM:
        return PolicyDecision(
            allowed=False,
            action_class=action_class,
            reason="Действие относится к системным и недоступно ИИ.",
        )
    low_description = (description or "").casefold()
    if name == "vision_click" and any(word in low_description for word in _RISKY_CLICK_WORDS):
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
