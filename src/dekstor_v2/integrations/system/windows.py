"""Native Windows actions implemented without a shell.

Every method returns ``(message, data)`` and raises :class:`SystemActionError`
with a Russian explanation when the OS refuses the operation.  Confirmation
for dangerous operations is enforced one layer above, in the command router.
"""

from __future__ import annotations

import ctypes
import io
import logging
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any

from ...constants import pictures_dir

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
CRITICAL_PROCESSES = {
    "system",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "explorer.exe",
    "dwm.exe",
    "fontdrvhost.exe",
    "audiodg.exe",
    "spoolsv.exe",
    "taskmgr.exe",
}


class SystemActionError(RuntimeError):
    pass


def _require_windows() -> None:
    if sys.platform != "win32":
        raise SystemActionError("Системные команды Dekstor доступны только в Windows 10/11.")


def _run(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SystemActionError(f"Не удалось выполнить системную команду: {exc}") from exc


def _copy_dib_to_clipboard(image) -> None:
    """Copy a Pillow image to the Windows clipboard as CF_DIB without pywin32."""
    if sys.platform != "win32":
        raise SystemActionError("Буфер обмена доступен только в Windows")
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="BMP")
    dib = buffer.getvalue()[14:]  # strip BITMAPFILEHEADER
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    handle = kernel32.GlobalAlloc(0x0002, len(dib))
    if not handle:
        raise SystemActionError("Недостаточно памяти для буфера обмена")
    pointer = kernel32.GlobalLock(handle)
    try:
        ctypes.memmove(pointer, dib, len(dib))
    finally:
        kernel32.GlobalUnlock(handle)
    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(handle)
        raise SystemActionError("Буфер обмена занят другим приложением")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(8, handle):  # CF_DIB
            kernel32.GlobalFree(handle)
            raise SystemActionError("Windows не приняла изображение в буфер обмена")
    finally:
        user32.CloseClipboard()


class WindowsSystemService:
    def __init__(self) -> None:
        self._volume = None

    @property
    def available(self) -> bool:
        return sys.platform == "win32"

    # ------------------------------------------------------------------
    # Dispatcher used by the action executor.
    # ------------------------------------------------------------------
    def run(self, operation: str, **params: Any) -> tuple[str, dict[str, Any]]:
        _require_windows()
        handlers = {
            "shutdown": self.shutdown,
            "restart": self.restart,
            "sleep": self.sleep,
            "hibernate": self.hibernate,
            "lock": self.lock,
            "empty_recycle_bin": self.empty_recycle_bin,
            "task_manager": self.task_manager,
            "explorer": self.explorer,
            "settings": self.open_settings,
            "control_panel": self.control_panel,
            "monitor_off": self.monitor_off,
            "volume_step": self.volume_step,
            "volume_set": self.volume_set,
            "volume_get": self.volume_get,
            "mute": self.set_mute,
            "screenshot": self.screenshot,
            "processes": self.processes,
            "kill_process": self.kill_process,
            "service_start": lambda name, **_: self.service_control(name, "start"),
            "service_stop": lambda name, **_: self.service_control(name, "stop"),
        }
        handler = handlers.get(operation)
        if handler is None:
            raise SystemActionError(f"Неизвестная системная операция: {operation}")
        result = handler(**params)
        if isinstance(result, tuple):
            return result
        return str(result), {}

    # ------------------------------------------------------------------
    # Power / session.
    # ------------------------------------------------------------------
    def shutdown(self, delay: int = 0, force: bool = False) -> tuple[str, dict[str, Any]]:
        delay = max(0, min(600, int(delay)))
        args = ["shutdown.exe", "/s", "/t", str(delay)]
        if force:
            args.append("/f")
        result = _run(args, timeout=10)
        if result.returncode != 0:
            raise SystemActionError(result.stderr.strip() or "Windows отклонила завершение работы")
        suffix = f" через {delay} секунд" if delay else ""
        return f"Компьютер выключается{suffix}.", {"delay": delay}

    def restart(self, delay: int = 0, force: bool = False) -> tuple[str, dict[str, Any]]:
        delay = max(0, min(600, int(delay)))
        args = ["shutdown.exe", "/r", "/t", str(delay)]
        if force:
            args.append("/f")
        result = _run(args, timeout=10)
        if result.returncode != 0:
            raise SystemActionError(result.stderr.strip() or "Windows отклонила перезагрузку")
        return "Компьютер перезагружается.", {"delay": delay}

    def sleep(self) -> tuple[str, dict[str, Any]]:
        try:
            ok = bool(ctypes.windll.powrprof.SetSuspendState(False, False, False))
        except Exception as exc:
            raise SystemActionError(f"Не удалось перейти в спящий режим: {exc}") from exc
        if not ok:
            raise SystemActionError("Windows не разрешила спящий режим (проверьте настройки питания).")
        return "Переход в спящий режим.", {}

    def hibernate(self) -> tuple[str, dict[str, Any]]:
        result = _run(["shutdown.exe", "/h"], timeout=10)
        if result.returncode != 0:
            raise SystemActionError(
                "Гибернация недоступна. Включите её командой powercfg /hibernate on (нужны права администратора)."
            )
        return "Переход в гибернацию.", {}

    def lock(self) -> tuple[str, dict[str, Any]]:
        try:
            if not ctypes.windll.user32.LockWorkStation():
                raise SystemActionError("Windows не заблокировала рабочую станцию.")
        except SystemActionError:
            raise
        except Exception as exc:
            raise SystemActionError(f"Не удалось заблокировать компьютер: {exc}") from exc
        return "Рабочая станция заблокирована.", {}

    def monitor_off(self) -> tuple[str, dict[str, Any]]:
        try:
            HWND_BROADCAST = 0xFFFF
            WM_SYSCOMMAND = 0x0112
            SC_MONITORPOWER = 0xF170
            ctypes.windll.user32.SendMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
        except Exception as exc:
            raise SystemActionError(f"Не удалось выключить монитор: {exc}") from exc
        return "Монитор выключен.", {}

    # ------------------------------------------------------------------
    # Shell / utilities.
    # ------------------------------------------------------------------
    def empty_recycle_bin(self) -> tuple[str, dict[str, Any]]:
        try:
            flags = 0x1 | 0x2 | 0x4  # no confirmation, no progress, no sound
            hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
        except Exception as exc:
            raise SystemActionError(f"Не удалось очистить корзину: {exc}") from exc
        if hr not in (0, 1, -2147418113):  # S_OK, S_FALSE (already empty), or unexpected
            raise SystemActionError(f"Windows вернула ошибку очистки корзины (HRESULT {hr}).")
        return "Корзина очищена.", {}

    def task_manager(self) -> tuple[str, dict[str, Any]]:
        try:
            subprocess.Popen(["taskmgr.exe"], creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            raise SystemActionError(f"Не удалось открыть Диспетчер задач: {exc}") from exc
        return "Диспетчер задач открыт.", {}

    def explorer(self, path: str | None = None) -> tuple[str, dict[str, Any]]:
        if path:
            raw = str(path).strip('"').strip()
            known = {
                "загрузки": "Downloads",
                "downloads": "Downloads",
                "документы": "Documents",
                "documents": "Documents",
                "рабочий стол": "Desktop",
                "desktop": "Desktop",
                "картинки": "Pictures",
                "изображения": "Pictures",
                "pictures": "Pictures",
                "музыка": "Music",
                "music": "Music",
                "видео": "Videos",
                "videos": "Videos",
                "домашняя": "",
                "профиль": "",
                "home": "",
            }
            folder = known.get(raw.casefold())
            if folder is not None:
                base = Path(os.environ.get("USERPROFILE", str(Path.home())))
                target = base / folder if folder else base
            else:
                target = Path(os.path.expandvars(os.path.expanduser(raw)))
            if not target.exists():
                raise SystemActionError(f"Папка не найдена: {target}")
            args = ["explorer.exe", str(target)]
        else:
            args = ["explorer.exe"]
        try:
            subprocess.Popen(args, creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            raise SystemActionError(f"Не удалось открыть Проводник: {exc}") from exc
        return "Проводник открыт." + (f" Папка: {path}" if path else ""), {"path": path or ""}

    def open_settings(self, uri: str = "ms-settings:") -> tuple[str, dict[str, Any]]:
        uri = str(uri).strip()
        if not uri.startswith("ms-settings:"):
            raise SystemActionError("Недопустимый URI настроек Windows")
        try:
            os.startfile(uri)  # type: ignore[attr-defined]
        except OSError as exc:
            raise SystemActionError(f"Не удалось открыть параметры Windows: {exc}") from exc
        return "Параметры Windows открыты.", {"uri": uri}

    def control_panel(self) -> tuple[str, dict[str, Any]]:
        try:
            subprocess.Popen(["control.exe"], creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            raise SystemActionError(f"Не удалось открыть Панель управления: {exc}") from exc
        return "Панель управления открыта.", {}

    # ------------------------------------------------------------------
    # Audio via Core Audio (pycaw, optional).
    # ------------------------------------------------------------------
    def _endpoint_volume(self):
        if self._volume is not None:
            return self._volume
        try:
            from comtypes import CoInitialize
            from pycaw.pycaw import AudioUtilities

            CoInitialize()
            device = AudioUtilities.GetSpeakers()
            volume = getattr(device, "EndpointVolume", None)
            if volume is None:
                from ctypes import POINTER, cast
                from pycaw.pycaw import IAudioEndpointVolume
                from comtypes import CLSCTX_ALL

                interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = cast(interface, POINTER(IAudioEndpointVolume))
            self._volume = volume
            return volume
        except Exception as exc:
            raise SystemActionError(
                "Регулировка громкости недоступна: установите pycaw и comtypes (setup.ps1 сделает это)."
            ) from exc

    def volume_get(self) -> tuple[str, dict[str, Any]]:
        volume = self._endpoint_volume()
        scalar = float(volume.GetMasterVolumeLevelScalar())
        muted = bool(volume.GetMute())
        return f"Громкость: {round(scalar * 100)}%" + (" (без звука)" if muted else ""), {
            "volume": scalar,
            "muted": muted,
        }

    def volume_set(self, value: float) -> tuple[str, dict[str, Any]]:
        scalar = max(0.0, min(1.0, float(value)))
        self._endpoint_volume().SetMasterVolumeLevelScalar(scalar, None)
        return f"Громкость установлена на {round(scalar * 100)}%.", {"volume": scalar}

    def volume_step(self, delta: float = 0.1) -> tuple[str, dict[str, Any]]:
        volume = self._endpoint_volume()
        current = float(volume.GetMasterVolumeLevelScalar())
        target = max(0.0, min(1.0, current + float(delta)))
        volume.SetMasterVolumeLevelScalar(target, None)
        if target > 0:
            volume.SetMute(0, None)
        return f"Громкость: {round(target * 100)}%.", {"volume": target}

    def set_mute(self, muted: bool = True) -> tuple[str, dict[str, Any]]:
        self._endpoint_volume().SetMute(1 if muted else 0, None)
        return ("Звук выключен." if muted else "Звук включён."), {"muted": bool(muted)}

    # ------------------------------------------------------------------
    # Screenshots.
    # ------------------------------------------------------------------
    def screenshot(self, mode: str = "screen", to_clipboard: bool = True) -> tuple[str, dict[str, Any]]:
        try:
            from PIL import ImageGrab
        except ImportError as exc:
            raise SystemActionError("Для скриншотов установите Pillow (pip install pillow).") from exc
        try:
            if mode == "window":
                hwnd = ctypes.windll.user32.GetForegroundWindow()
                rect = wintypes.RECT()
                ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
                box = (rect.left, rect.top, rect.right, rect.bottom)
                if box[2] <= box[0] or box[3] <= box[1]:
                    raise SystemActionError("Не удалось определить границы активного окна")
                image = ImageGrab.grab(bbox=box, all_screens=True)
            else:
                image = ImageGrab.grab(all_screens=True)
            out_dir = pictures_dir()
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"screenshot-{datetime.now().strftime('%Y%m%d-%H%M%S')}.png"
            image.save(path, "PNG")
            copied = False
            if to_clipboard:
                try:
                    _copy_dib_to_clipboard(image)
                    copied = True
                except Exception as exc:
                    log.warning("Clipboard copy failed: %s", exc)
            message = f"Скриншот сохранён: {path}"
            if copied:
                message += " (скопирован в буфер обмена)"
            return message, {"path": str(path), "clipboard": copied, "width": image.width, "height": image.height}
        except SystemActionError:
            raise
        except Exception as exc:
            raise SystemActionError(f"Не удалось сделать скриншот: {exc}") from exc

    # ------------------------------------------------------------------
    # Processes and services.
    # ------------------------------------------------------------------
    def processes(self, limit: int = 25) -> tuple[str, dict[str, Any]]:
        try:
            import psutil
        except ImportError as exc:
            raise SystemActionError("Для списка процессов установите psutil.") from exc
        rows: list[dict[str, Any]] = []
        for proc in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
            try:
                info = proc.info
                memory = info.get("memory_info")
                rows.append(
                    {
                        "pid": info["pid"],
                        "name": info.get("name") or "?",
                        "rss_mb": round((memory.rss if memory else 0) / (1024 * 1024), 1),
                        "cpu": info.get("cpu_percent") or 0.0,
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        rows.sort(key=lambda item: item["rss_mb"], reverse=True)
        rows = rows[: max(1, min(100, int(limit)))]
        return f"Загружено процессов: {len(rows)}.", {"processes": rows}

    def kill_process(self, name: str, force: bool = False) -> tuple[str, dict[str, Any]]:
        name = str(name).strip()
        if not name:
            raise SystemActionError("Не указано имя процесса")
        if name.casefold() in CRITICAL_PROCESSES:
            raise SystemActionError(f"Процесс «{name}» защищён: завершение заблокировано.")
        try:
            import psutil
        except ImportError as exc:
            raise SystemActionError("Для управления процессами установите psutil.") from exc
        terminated: list[int] = []
        normalized = name.casefold()
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                proc_name = (proc.info.get("name") or "").casefold()
                if proc_name == normalized or proc_name == f"{normalized}.exe":
                    proc.terminate()
                    terminated.append(proc.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if not terminated:
            raise SystemActionError(f"Процесс «{name}» не найден")
        psutil.wait_procs([psutil.Process(pid) for pid in terminated if psutil.pid_exists(pid)], timeout=3)
        if force:
            for pid in terminated:
                if psutil.pid_exists(pid):
                    try:
                        psutil.Process(pid).kill()
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
        return f"Завершено процессов: {len(terminated)}.", {"pids": terminated, "name": name}

    def service_control(self, name: str, action: str = "start") -> tuple[str, dict[str, Any]]:
        name = str(name).strip()
        if not re.fullmatch(r"[A-Za-z0-9_.\- ]{1,80}", name):
            raise SystemActionError("Недопустимое имя службы Windows")
        action = action.lower()
        if action not in {"start", "stop", "restart", "status"}:
            raise SystemActionError("Служба: допустимы start, stop, restart или status")
        if action == "restart":
            self.service_control(name, "stop")
            time.sleep(1)
            return self.service_control(name, "start")
        args = ["sc.exe", "query" if action == "status" else action, name]
        result = _run(args, timeout=25)
        output = (result.stdout or "").strip()
        if result.returncode not in (0, 1056, 1060, 1062):
            raise SystemActionError(output or result.stderr.strip() or f"Служба «{name}» вернула ошибку")
        if action in {"start", "stop"} and "Access is denied" in output:
            raise SystemActionError("Нужны права администратора для управления этой службой.")
        return f"Служба «{name}»: {action}.", {"service": name, "action": action, "output": output[:2000]}
