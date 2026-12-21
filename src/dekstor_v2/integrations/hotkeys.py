"""Global Windows hotkeys with graceful fallback keyboard → pynput."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)


class GlobalHotkeyManager:
    def __init__(self) -> None:
        self._backend = ""
        self._last_error = ""
        self._keyboard = None
        self._pynput = None
        self._pynput_hotkeys = None
        self._handles: list[object] = []
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return self._backend in {"keyboard", "pynput"}

    @property
    def last_error(self) -> str:
        return self._last_error

    def _choose_backend(self) -> str:
        if self._backend:
            return self._backend
        try:
            import keyboard

            self._keyboard = keyboard
            self._backend = "keyboard"
            return self._backend
        except Exception as exc:
            self._last_error = str(exc)
        try:
            from pynput import keyboard as pynput_keyboard

            self._pynput = pynput_keyboard
            self._backend = "pynput"
            return self._backend
        except Exception as exc:
            self._last_error = str(exc)
        return ""

    @staticmethod
    def _pynput_combo(combo: str) -> str:
        parts = [part.strip().lower() for part in combo.replace(" ", "").split("+") if part.strip()]
        mapping = {"ctrl": "<ctrl>", "alt": "<alt>", "shift": "<shift>", "win": "<cmd>"}
        return "+".join(mapping.get(part, part) for part in parts)

    def register(self, mapping: dict[str, Callable[[], None]]) -> bool:
        self.unregister()
        backend = self._choose_backend()
        if not backend:
            return False
        try:
            with self._lock:
                if backend == "keyboard":
                    assert self._keyboard is not None
                    for combo, callback in mapping.items():
                        if not combo:
                            continue
                        self._handles.append(self._keyboard.add_hotkey(combo, callback, suppress=False))
                else:
                    assert self._pynput is not None
                    hotkeys = {
                        self._pynput_combo(combo): self._wrap(callback)
                        for combo, callback in mapping.items()
                        if combo
                    }
                    self._pynput_hotkeys = self._pynput.GlobalHotKeys(hotkeys)
                    self._pynput_hotkeys.start()
            return True
        except Exception as exc:
            self._last_error = str(exc)
            log.warning("Global hotkeys registration failed: %s", exc)
            self.unregister()
            return False

    @staticmethod
    def _wrap(callback: Callable[[], None]) -> Callable[[], None]:
        def wrapped() -> None:
            try:
                callback()
            except Exception:
                log.exception("Hotkey callback failed")

        return wrapped

    def unregister(self) -> None:
        with self._lock:
            if self._backend == "keyboard" and self._keyboard is not None:
                for handle in self._handles:
                    try:
                        self._keyboard.remove_hotkey(handle)
                    except Exception:
                        pass
            elif self._backend == "pynput" and self._pynput_hotkeys is not None:
                try:
                    self._pynput_hotkeys.stop()
                except Exception:
                    pass
            self._handles.clear()
            self._pynput_hotkeys = None
