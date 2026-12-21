"""Windows 11 Mica/acrylic, dark title bar and rounded corners via DWM."""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWCP_ROUND = 2
DWMSBT_MAINWINDOW = 2  # Mica


def _set_attribute(hwnd: int, attribute: int, value: int, size: int = 4) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, attribute, ctypes.byref(ctypes.c_int(value)), size
        )
        return result == 0
    except Exception as exc:
        log.debug("DWM attribute %s failed: %s", attribute, exc)
        return False


def apply_window_effects(window, theme: str = "dark", mica: bool = True) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
    except Exception:
        return
    from .theme import resolve_theme

    _set_attribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if resolve_theme(theme) == "dark" else 0)
    _set_attribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
    if mica:
        _set_attribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_MAINWINDOW)
