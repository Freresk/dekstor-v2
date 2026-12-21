"""App profiles for the V3 operator: Discord and «Мир танков» / Lesta.

Profiles are optional accelerators: they use hotkeys/UIA/desktop shortcuts for
speed and reliability.  Unknown apps are handled by the generic operator (in
this alpha: planner can report unsupported/clarify rather than clicking blind).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

import pyautogui

from ..integrations.system.automation import UIAutomationService
from ..integrations.system.desktop import DesktopShortcutService
from ..integrations.system.vision import VisionOperatorService

log = logging.getLogger(__name__)

ConfirmCallback = Callable[[str, str], Awaitable[bool]]


class ProfileError(RuntimeError):
    pass


def _visible_windows() -> list[tuple[int, str]]:
    try:
        import win32gui

        result: list[tuple[int, str]] = []

        def callback(hwnd, _extra):
            if win32gui.IsWindowVisible(hwnd):
                title = str(win32gui.GetWindowText(hwnd) or "").strip()
                if title:
                    result.append((int(hwnd), title))

        win32gui.EnumWindows(callback, None)
        return result
    except Exception:
        return []


def _find_window(parts: list[str], *, exclude: tuple[str, ...] = ()) -> tuple[int, str] | None:
    low_parts = [p.casefold() for p in parts if p]
    for hwnd, title in _visible_windows():
        low = title.casefold()
        if any(bad.casefold() in low for bad in exclude):
            continue
        if any(part in low for part in low_parts):
            return hwnd, title
    return None


def _focus_window(hwnd: int) -> None:
    try:
        import win32con
        import win32gui

        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            # Windows may reject SetForegroundWindow if our process is not the
            # foreground app; a harmless Alt tap usually releases that lock.
            try:
                pyautogui.press("alt")
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass
        if win32gui.GetForegroundWindow() != hwnd:
            try:
                win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
                time.sleep(0.12)
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass
        if win32gui.GetForegroundWindow() != hwnd:
            try:
                import ctypes
                import win32api
                import win32process

                user32 = ctypes.windll.user32
                current = win32api.GetCurrentThreadId()
                fg = win32gui.GetForegroundWindow()
                fg_thread = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
                target_thread = win32process.GetWindowThreadProcessId(hwnd)[0]
                attached: list[int] = []
                for other in {fg_thread, target_thread}:
                    if other and other != current:
                        try:
                            if user32.AttachThreadInput(current, other, True):
                                attached.append(other)
                        except Exception:
                            pass
                try:
                    win32gui.BringWindowToTop(hwnd)
                    win32gui.SetForegroundWindow(hwnd)
                finally:
                    for other in attached:
                        try:
                            user32.AttachThreadInput(current, other, False)
                        except Exception:
                            pass
                time.sleep(0.3)
            except Exception:
                pass
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        time.sleep(0.35)
        if win32gui.GetForegroundWindow() != hwnd:
            title = str(win32gui.GetWindowText(hwnd) or hwnd)
            raise ProfileError(
                f"Windows не разрешил переключить фокус на окно «{title}» — "
                "активируйте его вручную и повторите."
            )
    except Exception as exc:
        raise ProfileError(f"Не удалось активировать окно: {exc}") from exc


def _hotkey(combo: str) -> None:
    keys = [part.strip().casefold() for part in (combo or "").split("+") if part.strip()]
    if not keys:
        raise ProfileError("Не задана горячая клавиша профиля.")
    aliases = {"control": "ctrl", "ctl": "ctrl", "win": "win"}
    try:
        pyautogui.hotkey(*[aliases.get(key, key) for key in keys])
    except Exception as exc:
        raise ProfileError(f"Не удалось нажать {combo}: {exc}") from exc


class AppProfiles:
    def __init__(
        self,
        *,
        automation: UIAutomationService | None = None,
        vision: VisionOperatorService | None = None,
        desktop: DesktopShortcutService | None = None,
    ) -> None:
        self.automation = automation or UIAutomationService()
        self.vision = vision
        self.desktop = desktop or DesktopShortcutService()

    # ------------------------------------------------------------------ Discord
    async def discord_toggle_mic(self, hotkey: str = "ctrl+shift+m", state: str = "toggle") -> dict[str, Any]:
        found = _find_window(["discord"])
        if not found:
            raise ProfileError("Окно Discord не найдено — запустите Discord и повторите.")
        hwnd, title = found
        _focus_window(hwnd)
        _hotkey(hotkey)
        await asyncio.sleep(0.7)
        action = "переключил" if state in {"toggle", ""} else ("выключил" if state == "off" else "включил")
        log.info("V3 profile discord: %s microphone via %s (window=%s)", action, hotkey, title)
        return {
            "success": True,
            "message": f"Discord: {action} микрофон (горячая клавиша {hotkey}).",
            "window": title,
            "hotkey": hotkey,
            "verification": "foreground_window+hotkey",
        }

    async def discord_toggle_deafen(self, hotkey: str = "ctrl+shift+d", state: str = "toggle") -> dict[str, Any]:
        found = _find_window(["discord"])
        if not found:
            raise ProfileError("Окно Discord не найдено — запустите Discord и повторите.")
        hwnd, title = found
        _focus_window(hwnd)
        _hotkey(hotkey)
        await asyncio.sleep(0.7)
        action = "переключил" if state in {"toggle", ""} else ("выключил" if state == "off" else "включил")
        log.info("V3 profile discord: %s deafen via %s (window=%s)", action, hotkey, title)
        return {
            "success": True,
            "message": f"Discord: {action} звук/наушники (горячая клавиша {hotkey}).",
            "window": title,
            "hotkey": hotkey,
            "verification": "foreground_window+hotkey",
        }

    # ------------------------------------------------------------ Tanks / Lesta
    def _tanks_shortcut(self, names: list[str]) -> dict[str, Any] | None:
        for name in names:
            shortcut = self.desktop.find(name)
            if shortcut:
                return shortcut
        # Fallback: any desktop shortcut containing "танк" or "lesta".
        for shortcut in self.desktop.shortcuts():
            low = str(shortcut.get("name") or "").casefold()
            if "танк" in low or "lesta" in low:
                return shortcut
        return None

    async def tanks_launch_play(
        self,
        *,
        app_names: list[str] | None = None,
        play_labels: list[str] | None = None,
        confirm: ConfirmCallback | None = None,
    ) -> dict[str, Any]:
        names = app_names or ["мир танков", "танки", "lesta game center", "tanki"]
        labels = play_labels or ["играть", "в бой", "play", "запустить"]
        game_window = _find_window(["мир танков", "tanki", "танки"])
        if game_window and "lesta" not in game_window[1].casefold():
            return {
                "success": True,
                "message": f"«Мир танков» уже запущен: {game_window[1]}.",
                "window": game_window[1],
                "verification": "window",
            }
        shortcut = self._tanks_shortcut(names)
        if not shortcut:
            raise ProfileError(
                "Не найден ярлык «Мир танков» / «Lesta Game Center» на рабочем столе."
            )
        self.desktop.open(shortcut)
        log.info("V3 profile tanks: launched shortcut %s", shortcut.get("name"))
        deadline = time.time() + 50.0
        launcher: tuple[int, str] | None = None
        while time.time() < deadline:
            launcher = _find_window(["lesta", "мир танков", "танки", "tanki", "wargaming"])
            if launcher:
                break
            await asyncio.sleep(0.8)
        if not launcher:
            raise ProfileError("Ярлык открыт, но окно Lesta/«Мир танков» не появилось за 50 секунд.")
        hwnd, title = launcher
        await asyncio.sleep(1.2)
        _focus_window(hwnd)
        clicked = False
        used = ""
        errors: list[str] = []
        for label in labels:
            try:
                self.automation.click(label, window=title)
                clicked = True
                used = f"UIA:{label}"
                break
            except Exception as exc:
                errors.append(f"UIA {label}: {exc}")
        if not clicked and self.vision is not None:
            try:
                await self.vision.click("кнопка Играть", window=title, confirm=None)
                clicked = True
                used = "vision:Играть"
            except Exception as exc:
                errors.append(f"vision: {exc}")
        if not clicked:
            raise ProfileError(
                "Окно лаунчера открыто, но кнопка «Играть» не найдена. "
                + ("; ".join(errors[-2:]) if errors else "")
            )
        # Give the launcher a moment to start the game and note the state.
        await asyncio.sleep(2.0)
        running = _find_window(["мир танков", "танки", "tanki"])
        # Do not wait for a 40 GB update: report exactly what is visible.
        if running:
            message = f"Нажал «Играть» в «{title}» ({used}); сейчас открыто: {running[1]}."
        else:
            message = f"Нажал «Играть» в «{title}» ({used}). Игра запускается; окно игры пока не появилось."
        log.info("V3 profile tanks: clicked play via %s", used)
        return {
            "success": True,
            "message": message,
            "launcher": title,
            "clicked": used,
            "window": running[1] if running else title,
            "verification": "launcher_clicked",
        }
