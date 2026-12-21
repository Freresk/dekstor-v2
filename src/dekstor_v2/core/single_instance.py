"""Windows named mutex to keep a single Dekstor instance."""

from __future__ import annotations

import ctypes
import logging
import sys

from ..constants import MUTEX_NAME

log = logging.getLogger(__name__)


class SingleInstance:
    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self._handle: int | None = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
            handle = kernel32.CreateMutexW(None, False, self.name)
            last_error = kernel32.GetLastError()
            if not handle:
                log.warning("CreateMutexW failed: %s", last_error)
                return True
            ERROR_ALREADY_EXISTS = 183
            if last_error == ERROR_ALREADY_EXISTS:
                kernel32.CloseHandle(handle)
                return False
            self._handle = handle
            return True
        except Exception as exc:
            log.warning("Single-instance check failed: %s", exc)
            return True

    def release(self) -> None:
        if self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None

    def __enter__(self) -> "SingleInstance":
        if not self.acquire():
            raise RuntimeError("Dekstor уже запущен")
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()
