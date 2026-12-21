"""Guarded AI computer-control tools.

The model never receives a shell or arbitrary mouse/keyboard access.  It can
only call a small set of guarded tools.  Routine typing/clicks/open-app steps
run directly; only actions that may close windows, change the system, delete,
install or pay require the controller's confirmation callback.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from ...core.command_policy import is_disruptive_action
from .automation import UIAutomationError, UIAutomationService

log = logging.getLogger(__name__)

ConfirmCallback = Callable[[str, str], Awaitable[bool]]

_READ_TOOLS = {"get_active_window", "list_windows", "read_window", "list_desktop_shortcuts", "ocr_window"}
_MUTATING_TOOLS = {"click_control", "type_text", "open_desktop_app", "click_vision"}
_SHELL_NAMES = {
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe",
    "wscript", "wscript.exe", "cscript", "cscript.exe", "mshta", "rundll32",
    "regsvr32", "bash", "wsl", "wt", "терминал", "командная строка",
}
_SENSITIVE_WINDOW_PARTS = (
    "банк", "bank", "сбер", "тинькофф", "tinkoff", "альфа-банк", "альфа банк",
    "втб", "открытие", "pay", "оплат", "крипт", "кошел", "wallet", "metamask",
    "1password", "keepass", "bitwarden", "парол", "password", "личный кабинет",
    "госуслуг", "gosuslugi",
)


def tool_definitions() -> list[dict[str, Any]]:
    def tool(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None):
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required or [],
                },
            },
        }

    return [
        tool("get_active_window", "Название активного окна Windows.", {}),
        tool("list_windows", "Список открытых окон.", {}),
        tool("list_desktop_shortcuts", "Ярлыки приложений и игр на рабочем столе.", {}),
        tool(
            "open_desktop_app",
            "Открыть приложение или игру по ярлыку рабочего стола. Обычно выполняется без подтверждения.",
            {"name": {"type": "string", "description": "Название ярлыка, например Roblox, Steam."}},
            ["name"],
        ),
        tool("read_window", "Прочитать доступные элементы активного или указанного окна.", {
            "window": {"type": "string", "description": "Часть заголовка окна; пусто — активное."},
        }),
        tool(
            "ocr_window",
            "Распознать текст в окне через Windows OCR и вернуть пронумерованные OCR-элементы.",
            {"window": {"type": "string", "description": "Часть заголовка окна; пусто — активное."}},
        ),
        tool(
            "click_vision",
            "Найти и нажать кнопку или иконку по описанию через локальные OCR + vision. "
            "Используй, если click_control не нашёл элемент или у кнопки нет доступного имени. "
            "Обычные элементы нажимает без подтверждения; опасные (закрыть/удалить/оплатить/системные) — с подтверждением. "
            "Скриншот в облако не отправляется.",
            {
                "description": {"type": "string", "description": "Что нажать: например «лайк», «Нравится», «создать»."},
                "window": {"type": "string", "description": "Часть заголовка окна; пусто — целевое/активное."},
            },
            ["description"],
        ),
        tool(
            "click_control",
            "Нажать кнопку/элемент по его имени. Обычно без подтверждения; закрывающие/опасные элементы подтверждаются.",
            {
                "name": {"type": "string", "description": "Видимое имя кнопки или элемента."},
                "window": {"type": "string", "description": "Часть заголовка окна; пусто — активное."},
            },
            ["name"],
        ),
        tool(
            "type_text",
            "Ввести текст в активное окно или поле. Выполняется без подтверждения.",
            {
                "text": {"type": "string", "description": "Текст для ввода."},
                "into": {"type": "string", "description": "Имя поля; пусто — активный фокус."},
                "window": {"type": "string", "description": "Часть заголовка окна."},
                "send": {"type": "boolean", "description": "Нажать Enter после ввода, чтобы отправить сообщение."},
            },
            ["text"],
        ),
    ]


class ComputerControlService:
    def __init__(self, vision=None) -> None:
        self.uia = UIAutomationService()
        self.vision = vision

    @staticmethod
    def _sensitive_title(title: str) -> bool:
        lowered = title.casefold()
        return any(part in lowered for part in _SENSITIVE_WINDOW_PARTS)

    def _guard(self, window: str = "") -> None:
        try:
            active = self.uia.active_window_title()
        except Exception:
            active = ""
        for title in (active, window):
            if title and self._sensitive_title(str(title)):
                raise UIAutomationError(
                    "Окно относится к банкам, паролям или платежам — управление через ИИ запрещено."
                )

    async def execute(self, name: str, args: dict[str, Any], confirm: ConfirmCallback) -> str:
        if name not in _READ_TOOLS | _MUTATING_TOOLS:
            raise UIAutomationError(f"Инструмент «{name}» не разрешён.")
        if name == "get_active_window":
            return self.uia.active_window_title()
        if name == "list_windows":
            return "\n".join(self.uia.list_windows()[:40])
        if name == "list_desktop_shortcuts":
            from .desktop import DesktopShortcutService

            return "\n".join(DesktopShortcutService().names(30))
        if name == "open_desktop_app":
            from .desktop import DesktopShortcutService

            label = str(args.get("name", "")).strip()
            if not label:
                raise UIAutomationError("Не указано название приложения.")
            if label.casefold().strip(".exe ") in _SHELL_NAMES or self._sensitive_title(label):
                raise UIAutomationError("Запуск оболочек и банковских/парольных приложений через ИИ запрещён.")
            service = DesktopShortcutService()
            shortcut = service.find(label)
            if shortcut is None:
                raise UIAutomationError(f"Ярлык «{label}» на рабочем столе не найден.")
            return service.open(shortcut)
        if name == "read_window":
            message, _ = self.uia.read_window(str(args.get("window", "")), limit=40)
            return message
        if name in {"ocr_window", "click_vision"}:
            if self.vision is None:
                raise UIAutomationError("Vision-модуль недоступен.")
            window = str(args.get("window", "")).strip()
            allowed = self.uia.active_window_title()
            self._guard(window or allowed)
            if name == "ocr_window":
                return await self.vision.ocr_window(window or allowed)
            description = str(args.get("description", "")).strip()
            if not description:
                raise UIAutomationError("Не указано описание элемента для Vision-клика.")
            return await self.vision.click(description, window or allowed, confirm)
        allowed = self.uia.active_window_title()
        self._guard(str(args.get("window", "")) or allowed)
        if name == "click_control":
            label = str(args.get("name", "")).strip()
            if not label:
                raise UIAutomationError("Не указана кнопка.")
            window = str(args.get("window", "")).strip()
            if is_disruptive_action(label):
                ok = await confirm(
                    "ИИ предлагает нажать опасный элемент",
                    f"Окно: {window or allowed}\nНажать: «{label}»\n\n"
                    "Это действие может закрыть окно/приложение или изменить систему.\n\nПодтвердить?",
                )
                if not ok:
                    return "Пользователь отменил нажатие."
            message, _ = self.uia.click(label, window)
            return message
        if name == "type_text":
            text = str(args.get("text", ""))
            if not text:
                raise UIAutomationError("Пустой текст.")
            into = str(args.get("into", "")).strip()
            window = str(args.get("window", "")).strip()
            send = bool(args.get("send", False))
            message, _ = self.uia.type_text(
                text, into, window, send=send, fallback_to_focus=True
            )
            return message
        raise UIAutomationError(f"Неизвестный инструмент: {name}")
