"""Autostart through HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "DekstorV3Test"


def _launch_command() -> str:
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable)
        return f'"{executable}" --minimized'
    executable = Path(sys.executable)
    return f'"{executable}" -m dekstor_v2 --minimized'


class AutostartManager:
    def __init__(self, value_name: str = VALUE_NAME) -> None:
        self.value_name = value_name

    @property
    def supported(self) -> bool:
        return sys.platform == "win32"

    def is_enabled(self) -> bool:
        if not self.supported:
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, self.value_name)
                return bool(value)
        except FileNotFoundError:
            return False
        except OSError as exc:
            log.warning("Не удалось прочитать автозапуск: %s", exc)
            return False

    def enable(self) -> bool:
        if not self.supported:
            return False
        try:
            import winreg

            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, self.value_name, 0, winreg.REG_SZ, _launch_command())
            return True
        except OSError as exc:
            log.error("Не удалось включить автозапуск: %s", exc)
            return False

    def disable(self) -> bool:
        if not self.supported:
            return False
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, self.value_name)
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            log.warning("Не удалось отключить автозапуск: %s", exc)
            return False

    def apply(self, enabled: bool) -> bool:
        return self.enable() if enabled else self.disable()
