"""Thin Windows UI Automation bridge used by local voice commands."""

from __future__ import annotations

import logging
import time
from typing import Any

log = logging.getLogger(__name__)


class UIAutomationError(RuntimeError):
    pass


class UIAutomationService:
    def _auto(self):
        try:
            import uiautomation as auto
        except ImportError as exc:
            raise UIAutomationError("UI Automation недоступен: установите uiautomation.") from exc
        auto.SetGlobalSearchTimeout(2.0)
        return auto

    @staticmethod
    def _top_window(auto):
        try:
            control = auto.GetForegroundControl()
            return control.GetTopLevelControl() or control
        except Exception:
            return None

    def _find_window(self, auto, title: str):
        title = title.strip().casefold()
        if not title:
            return self._top_window(auto)
        root = auto.GetRootControl()
        try:
            windows = root.GetChildren()
        except Exception:
            windows = []
        for window in windows:
            try:
                if title in str(window.Name or "").casefold():
                    return window
            except Exception:
                continue
        return None

    @staticmethod
    def _find_casefold(scope, name: str):
        """Case-insensitive fallback for UIA names.

        Voice input is normalized to lowercase («сохранить»), while the real
        control is usually «Сохранить».  uiautomation's Name/SubName match is
        case-sensitive, so walk the tree and compare casefolded names.
        """
        target = name.casefold()
        queue = [scope]
        visited = 0
        fallback = None
        container_types = {"WindowControl", "PaneControl", "DocumentControl", "GroupControl"}
        while queue and visited < 5000:
            current = queue.pop(0)
            visited += 1
            try:
                current_name = str(getattr(current, "Name", "") or "").strip()
                if current_name and target in current_name.casefold():
                    if str(getattr(current, "ControlTypeName", "")) not in container_types:
                        return current
                    if fallback is None:
                        fallback = current
                queue.extend(current.GetChildren())
            except Exception:
                continue
        return fallback

    def _find_control(self, auto, name: str, window, kind: str):
        name = name.strip()
        if not name:
            raise UIAutomationError("Не указано название элемента.")
        parent = window or auto.GetRootControl()
        candidates = [parent]
        if window is not None:
            candidates.append(auto.GetRootControl())
        for scope in candidates:
            try:
                control = scope.Control(searchDepth=20, Name=name)
                if control and control.Exists(0, 0):
                    return control
            except Exception:
                pass
            try:
                control = scope.Control(searchDepth=20, SubName=name)
                if control and control.Exists(0, 0):
                    return control
            except Exception:
                pass
            control = self._find_casefold(scope, name)
            if control is not None:
                return control
        raise UIAutomationError(f"Элемент «{name}» ({kind}) не найден в активном окне.")

    def list_windows(self) -> list[str]:
        auto = self._auto()
        names: list[str] = []
        try:
            for window in auto.GetRootControl().GetChildren():
                name = str(getattr(window, "Name", "") or "").strip()
                if name and name not in names:
                    names.append(name)
        except Exception as exc:
            raise UIAutomationError(f"Не удалось получить список окон: {exc}") from exc
        return names

    def active_window_title(self) -> str:
        auto = self._auto()
        window = self._top_window(auto)
        return str(getattr(window, "Name", "") or "")

    @staticmethod
    def _activate_window(window) -> None:
        if window is None:
            return
        try:
            window.SetActive()
            window.SetFocus()
        except Exception:
            try:
                window.SetFocus()
            except Exception:
                pass

    @staticmethod
    def _ensure_foreground(window) -> None:
        """Bring the target window forward without resetting its focused control.

        ``SetActive`` + ``SetFocus`` moves focus to the window itself; in a
        browser that drops DOM focus from a focused search box and subsequent
        spaces scroll the page instead of typing.  Plain Win32 foreground
        activation preserves the browser's active element.
        """
        if window is None:
            return
        try:
            import win32gui

            hwnd = int(getattr(window, "NativeWindowHandle", 0) or 0)
        except Exception:
            hwnd = 0
        if not hwnd:
            return
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, 9)
            if win32gui.GetForegroundWindow() != hwnd:
                win32gui.SetForegroundWindow(hwnd)
                time.sleep(0.18)
            if win32gui.GetForegroundWindow() != hwnd:
                # Last-resort activation; do not call SetFocus here.
                try:
                    window.SetActive()
                except Exception:
                    pass
                time.sleep(0.12)
        except Exception:
            log.debug("Could not bring target window to foreground", exc_info=True)

    def focus_window(self, title: str) -> tuple[str, dict[str, Any]]:
        auto = self._auto()
        window = self._find_window(auto, title)
        if window is None:
            raise UIAutomationError(f"Окно «{title}» не найдено.")
        try:
            window.SetActive()
            window.SetFocus()
        except Exception:
            try:
                window.SetFocus()
            except Exception as exc:
                raise UIAutomationError(f"Не удалось активировать окно: {exc}") from exc
        return f"Активировал окно «{window.Name}».", {"window": str(window.Name)}

    _CONTROL_ALIASES = {
        "лайк": ("нравится", "like", "лайк"),
        "нравится": ("нравится", "like", "лайк"),
        "создать": ("создать", "create", "новый"),
        "мой канал": ("мой канал", "my channel", "канал"),
    }
    _BUTTON_HOTKEYS = {
        "назад": ("alt", "left"),
        "вперёд": ("alt", "right"),
        "вперед": ("alt", "right"),
        "обновить": ("f5",),
        "закрыть": ("alt", "f4"),
        "закрыть окно": ("alt", "f4"),
        "закрыть окна": ("alt", "f4"),
        "закрыть приложение": ("alt", "f4"),
        "закрыть вкладку": ("ctrl", "w"),
        "следующее видео": ("shift", "n"),
        "следующий ролик": ("shift", "n"),
        "next video": ("shift", "n"),
        "предыдущее видео": ("shift", "p"),
        "предыдущий ролик": ("shift", "p"),
        "вкладка назад": ("ctrl", "shift", "tab"),
        "вкладка вперёд": ("ctrl", "tab"),
        "вкладка вперед": ("ctrl", "tab"),
    }
    _VIDEO_HOTKEYS = {
        "следующее видео", "следующий ролик", "next video",
        "предыдущее видео", "предыдущий ролик",
    }

    def _desktop_fallback(self, name: str) -> tuple[str, dict[str, Any]] | None:
        try:
            from .desktop import DesktopShortcutService

            service = DesktopShortcutService()
            shortcut = service.find(name)
            if shortcut is None:
                return None
            return service.open(shortcut), {"desktop_shortcut": shortcut["name"]}
        except Exception as exc:
            log.debug("Desktop shortcut fallback failed: %s", exc)
            return None

    def _hotkey_fallback(self, name: str, target=None) -> tuple[str, dict[str, Any]] | None:
        key = name.strip().casefold()
        combo = self._BUTTON_HOTKEYS.get(key)
        if not combo:
            return None
        # Shift+N / Shift+P are YouTube shortcuts.  Do not type them into an
        # unrelated app just because UIA did not find a "next video" button.
        if key in self._VIDEO_HOTKEYS:
            title = str(getattr(target, "Name", "") or "") if target is not None else ""
            if "youtube" not in title.casefold():
                return None
        if target is not None:
            self._ensure_foreground(target)
            time.sleep(0.12)
        try:
            import pyautogui

            if len(combo) == 1:
                pyautogui.press(combo[0])
            else:
                pyautogui.hotkey(*combo)
            return f"Нажал: {'+'.join(combo)}.", {"hotkey": list(combo)}
        except Exception as exc:
            log.debug("Hotkey fallback failed: %s", exc)
            return None

    def click(self, name: str, window: str = "") -> tuple[str, dict[str, Any]]:
        auto = self._auto()
        target = self._find_window(auto, window) if window else self._top_window(auto)
        if window:
            self._activate_window(target)
        try:
            control = self._find_control(auto, name, target, "элемент")
        except UIAutomationError:
            control = None
            for alias in self._CONTROL_ALIASES.get(name.strip().casefold(), ()):
                try:
                    control = self._find_control(auto, alias, target, "элемент")
                    break
                except UIAutomationError:
                    continue
            if control is None:
                # "Нажми кнопку Roblox": the desktop icon is a shortcut, not a
                # button in the active app window.  Try it even when the user
                # was working in another window; hotkeys activate the target.
                fallback = self._desktop_fallback(name)
                if fallback is None:
                    fallback = self._hotkey_fallback(name, target)
                if fallback is not None:
                    return fallback
                raise
        try:
            is_password = bool(getattr(control, "IsPassword", False))
        except Exception:
            is_password = False
        if is_password:
            raise UIAutomationError("Это поле пароля — нажатия через ИИ запрещены.")
        try:
            control.Click(simulateMove=False)
        except Exception:
            try:
                control.GetInvokePattern().Invoke()
            except Exception as exc:
                fallback = self._hotkey_fallback(name, target)
                if fallback is not None:
                    return fallback
                raise UIAutomationError(f"Не удалось нажать «{name}»: {exc}") from exc
        try:
            control_name = str(control.Name)
        except Exception:
            control_name = name
        return f"Нажал «{name}».", {"control": control_name}

    def type_text(
        self,
        text: str,
        into: str = "",
        window: str = "",
        send: bool = False,
        *,
        fallback_to_focus: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        auto = self._auto()
        target = self._find_window(auto, window) if window else self._top_window(auto)
        if window:
            # Preserve the user's focused input (search box in Chrome/YouTube).
            self._ensure_foreground(target)
            if getattr(auto, "GetFocusedControl", None) is not None:
                try:
                    focused = auto.GetFocusedControl()
                    log.debug(
                        "Typing target=%r focused=%r/%s",
                        getattr(target, "Name", ""),
                        getattr(focused, "Name", "") if focused is not None else "",
                        getattr(focused, "ControlTypeName", "") if focused is not None else "",
                    )
                except Exception:
                    pass
        if into:
            control = None
            try:
                control = self._find_control(auto, into, target, "поле ввода")
            except UIAutomationError:
                if not fallback_to_focus:
                    raise
                # AI plans may describe a field ("строка поиска") that is not
                # a real UIA name.  The preceding click_vision already put
                # focus into the field, so type into the active focus instead.
                log.info("Field %r not found; typing into current focus", into)
            if control is not None:
                if getattr(control, "IsPassword", False):
                    raise UIAutomationError("Это поле пароля — ввод через ИИ запрещён.")
                try:
                    control.SetFocus()
                    pattern = control.GetValuePattern()
                    pattern.SetValue(text)
                    message = f"Ввёл текст в «{into}»."
                    if send:
                        auto.SendKeys("{Enter}", waitTime=0.05)
                        message += " Отправил (Enter)."
                    return message, {"control": str(control.Name), "send": send}
                except Exception:
                    try:
                        control.SetFocus()
                    except Exception:
                        pass
        try:
            auto.SendKeys(text, waitTime=0.02)
            if send:
                auto.SendKeys("{Enter}", waitTime=0.05)
        except Exception as exc:
            raise UIAutomationError(f"Не удалось ввести текст: {exc}") from exc
        return ("Ввёл текст." + (" Отправил (Enter)." if send else "")), {
            "length": len(text),
            "send": send,
        }

    def read_window(self, window: str = "", limit: int = 60) -> tuple[str, dict[str, Any]]:
        auto = self._auto()
        target = self._find_window(auto, window) if window else self._top_window(auto)
        if target is None:
            raise UIAutomationError("Активное окно не найдено.")
        names: list[str] = []
        try:
            def walk(control, depth: int) -> None:
                if depth > 4 or len(names) >= limit:
                    return
                try:
                    text = str(getattr(control, "Name", "") or "").strip()
                    if text and text not in names:
                        names.append(text)
                    for child in control.GetChildren():
                        walk(child, depth + 1)
                except Exception:
                    return

            walk(target, 0)
        except Exception as exc:
            raise UIAutomationError(f"Не удалось прочитать окно: {exc}") from exc
        return f"Окно «{getattr(target, 'Name', '')}»: " + "; ".join(names[:limit]), {
            "window": str(getattr(target, "Name", "")),
            "items": names[:limit],
        }

    def run(self, action: str, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if action == "active":
            return self.active_window_title(), {}
        if action == "focus":
            return self.focus_window(str(params.get("title", "")))
        if action == "click":
            return self.click(str(params.get("name", "")), str(params.get("window", "")))
        if action == "type":
            return self.type_text(
                str(params.get("text", "")),
                str(params.get("into", "")),
                str(params.get("window", "")),
                send=bool(params.get("send", False)),
            )
        if action == "read":
            return self.read_window(str(params.get("window", "")))
        raise UIAutomationError(f"Неизвестное действие UI Automation: {action}")
