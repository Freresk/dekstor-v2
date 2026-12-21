"""Low-level desktop input and full-screen capture for the Skydive-style agent.

Keyboard events from pyautogui were not delivered in the user's actual V3
session (Ctrl+N, Ctrl+V, Ctrl+Shift+M all silently did nothing), while mouse
clicks worked.  This module therefore sends keyboard input through Windows
SendInput directly (including KEYEVENTF_UNICODE for Cyrillic text) and keeps
pyautogui only as a fallback for mouse events.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from ..constants import cache_dir

_ULONG_PTR = ctypes.c_size_t
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_KEYEVENTF_EXTENDEDKEY = 0x0001
_INPUT_KEYBOARD = 1
_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000

_USER32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_VK = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "cmd": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "printscreen": 0x2C,
    "pause": 0x13,
    "capslock": 0x14,
}
for _i in range(1, 13):
    _VK[f"f{_i}"] = 0x6F + _i


def _send_inputs(inputs: list[_INPUT]) -> None:
    if not inputs:
        return
    if _USER32 is None:
        raise RuntimeError("SendInput доступен только на Windows")
    array = (_INPUT * len(inputs))(*inputs)
    sent = _USER32.SendInput(len(inputs), ctypes.byref(array), ctypes.sizeof(_INPUT))
    if sent != len(inputs):
        raise RuntimeError(f"SendInput отправил {sent} из {len(inputs)} событий")


def _mouse_event(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> _INPUT:
    inp = _INPUT()
    inp.type = _INPUT_MOUSE
    inp.mi = _MOUSEINPUT(
        dx=dx,
        dy=dy,
        mouseData=ctypes.c_uint32(data).value,
        dwFlags=flags,
        time=0,
        dwExtraInfo=0,
    )
    return inp


def _abs_mouse_coords(x: int, y: int) -> tuple[int, int]:
    """Convert pixels to the 0..65535 absolute coordinate space."""
    vx = _USER32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    vy = _USER32.GetSystemMetrics(77)
    vw = _USER32.GetSystemMetrics(78)
    vh = _USER32.GetSystemMetrics(79)
    if vw <= 0 or vh <= 0:
        vx = vy = 0
        vw, vh = _USER32.GetSystemMetrics(0), _USER32.GetSystemMetrics(1)
    nx = int(round((int(x) - vx) * 65535 / max(1, vw - 1)))
    ny = int(round((int(y) - vy) * 65535 / max(1, vh - 1)))
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def _mouse_move_abs(x: int, y: int) -> None:
    nx, ny = _abs_mouse_coords(x, y)
    _send_inputs([_mouse_event(_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK, nx, ny)])


def _vk_event(vk: int, *, up: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = _INPUT_KEYBOARD
    inp.ki = _KEYBDINPUT(
        wVk=vk,
        wScan=0,
        dwFlags=_KEYEVENTF_KEYUP if up else 0,
        time=0,
        dwExtraInfo=0,
    )
    return inp


def _unicode_event(code_unit: int, *, up: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = _INPUT_KEYBOARD
    flags = _KEYEVENTF_UNICODE
    if up:
        flags |= _KEYEVENTF_KEYUP
    inp.ki = _KEYBDINPUT(
        wVk=0,
        wScan=code_unit,
        dwFlags=flags,
        time=0,
        dwExtraInfo=0,
    )
    return inp


def _vk_for(token: str) -> int:
    low = token.casefold().strip()
    if low in _VK:
        return _VK[low]
    if len(low) == 1:
        # Latin letters/digits are layout-independent VK codes; VkKeyScanW
        # returns -1 for them under a Russian layout (real alpha.19 bug:
        # "ctrl+n" → "Неизвестная клавиша: n").
        if "a" <= low <= "z":
            return 0x41 + (ord(low) - ord("a"))
        if "0" <= low <= "9":
            return 0x30 + (ord(low) - ord("0"))
        # VkKeyScanW maps a character to its virtual-key code; the high byte
        # contains the required shift state.  For plain ASCII letters/digits
        # this is straightforward; Cyrillic letters use Unicode events instead.
        res = _USER32.VkKeyScanW(ord(low))
        if res != -1:
            return res & 0xFF
    raise ValueError(f"Неизвестная клавиша: {token}")


def send_unicode_text(text: str, *, per_char_delay: float = 0.012) -> int:
    """Type Unicode text via SendInput KEYEVENTF_UNICODE.

    Works for Cyrillic/latin regardless of the active keyboard layout.
    Returns the number of UTF-16 code units sent.
    """
    data = str(text or "").encode("utf-16-le")
    units = [int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)]
    if not units:
        return 0
    # Send in small batches to stay responsive and allow the target to process.
    for start in range(0, len(units), 24):
        batch = units[start : start + 24]
        events: list[_INPUT] = []
        for unit in batch:
            events.append(_unicode_event(unit))
            events.append(_unicode_event(unit, up=True))
        _send_inputs(events)
        time.sleep(max(0.0, per_char_delay) * len(batch))
    return len(units)


def send_key_combo(combo: str) -> None:
    """Send a key combo such as 'enter', 'ctrl+v', 'alt+tab', 'ctrl+shift+m'."""
    tokens = [t.strip() for t in str(combo or "").replace(" ", "").split("+") if t.strip()]
    if not tokens:
        raise ValueError("Пустая комбинация клавиш")
    modifiers = {"ctrl", "control", "alt", "shift", "win", "cmd"}
    vks: list[tuple[int, bool]] = []
    for token in tokens:
        low = token.casefold()
        vk = _vk_for(low)
        # Alt on its own can be treated specially in some apps; still send
        # virtual key down/up like a normal key.
        vks.append((vk, low in modifiers))
    events: list[_INPUT] = []
    for vk, _mod in vks:
        events.append(_vk_event(vk))
    for vk, _mod in reversed(vks):
        events.append(_vk_event(vk, up=True))
    _send_inputs(events)
    time.sleep(0.03)


def send_click(x: int, y: int, *, button: str = "left", double: bool = False) -> None:
    """Move the pointer and click using SendInput (mouse events).

    Keyboard SendInput worked in real user sessions, while legacy
    pyautogui/mouse_event clicks often did not land (icons/taskbar/mic were
    missed).  Absolute SendInput mouse events with explicit down/up are used
    now; pyautogui remains only as an exception fallback.
    """
    px, py = int(x), int(y)
    right = button == "right"
    down = _MOUSEEVENTF_RIGHTDOWN if right else _MOUSEEVENTF_LEFTDOWN
    up = _MOUSEEVENTF_RIGHTUP if right else _MOUSEEVENTF_LEFTUP
    try:
        _mouse_move_abs(px, py)
        time.sleep(0.08)
        _send_inputs([_mouse_event(down)])
        time.sleep(0.06)
        _send_inputs([_mouse_event(up)])
        if double:
            time.sleep(0.09)
            _send_inputs([_mouse_event(down)])
            time.sleep(0.05)
            _send_inputs([_mouse_event(up)])
        time.sleep(0.12)
    except Exception:
        import pyautogui

        pyautogui.moveTo(px, py, duration=0.08)
        if right:
            pyautogui.rightClick(px, py)
        elif double:
            pyautogui.doubleClick(px, py, interval=0.1)
        else:
            pyautogui.click(px, py)
        time.sleep(0.12)


def send_scroll(x: int, y: int, delta: int) -> None:
    try:
        _mouse_move_abs(int(x), int(y))
        time.sleep(0.05)
        _send_inputs([_mouse_event(_MOUSEEVENTF_WHEEL, 0, 0, int(delta) * 120)])
        time.sleep(0.15)
    except Exception:
        import pyautogui

        pyautogui.moveTo(int(x), int(y), duration=0.05)
        pyautogui.scroll(int(delta))
        time.sleep(0.15)


def send_drag(x1: int, y1: int, x2: int, y2: int) -> None:
    try:
        _mouse_move_abs(int(x1), int(y1))
        time.sleep(0.08)
        _send_inputs([_mouse_event(_MOUSEEVENTF_LEFTDOWN)])
        steps = 12
        for i in range(1, steps + 1):
            nx = int(round(x1 + (x2 - x1) * i / steps))
            ny = int(round(y1 + (y2 - y1) * i / steps))
            _mouse_move_abs(nx, ny)
            time.sleep(0.025)
        _send_inputs([_mouse_event(_MOUSEEVENTF_LEFTUP)])
        time.sleep(0.2)
    except Exception:
        import pyautogui

        pyautogui.moveTo(int(x1), int(y1), duration=0.08)
        pyautogui.dragTo(int(x2), int(y2), duration=0.35, button="left")
        time.sleep(0.2)


def cursor_pos() -> tuple[int, int]:
    try:
        import win32api

        pos = win32api.GetCursorPos()
        return int(pos[0]), int(pos[1])
    except Exception:
        return 0, 0


def screen_size() -> tuple[int, int]:
    try:
        import win32api
        # Virtual screen (union of all monitors): SM_XVIRTUALSCREEN=76 ...
        w = win32api.GetSystemMetrics(78)
        h = win32api.GetSystemMetrics(79)
        if w > 0 and h > 0:
            return int(w), int(h)
        return int(win32api.GetSystemMetrics(0)), int(win32api.GetSystemMetrics(1))
    except Exception:
        return 1920, 1080


class ScreenShot:
    def __init__(self, path: Path, width: int, height: int, left: int = 0, top: int = 0):
        self.path = path
        self.width = width
        self.height = height
        self.left = left
        self.top = top


def capture_full_screen(*, prefix: str = "agent") -> ScreenShot:
    """Capture all monitors (virtual screen) into the app's screenshots folder."""
    from PIL import ImageGrab

    folder = cache_dir() / "screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = folder / f"{prefix}-{stamp}-{int(time.time() * 1000) % 1000:03d}.png"
    image = ImageGrab.grab(all_screens=True)
    image.save(path)
    left, top = 0, 0
    try:
        import win32api

        vx = int(win32api.GetSystemMetrics(76))
        vy = int(win32api.GetSystemMetrics(77))
        vw = int(win32api.GetSystemMetrics(78))
        vh = int(win32api.GetSystemMetrics(79))
        if vw == image.width and vh == image.height:
            left, top = vx, vy
    except Exception:
        pass
    return ScreenShot(path=path, width=image.width, height=image.height, left=left, top=top)


def active_window_title() -> str:
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        return str(win32gui.GetWindowText(hwnd) or "") if hwnd else ""
    except Exception:
        return ""
