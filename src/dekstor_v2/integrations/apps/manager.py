"""Discover and launch Windows applications without invoking a shell."""

from __future__ import annotations

import glob
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ...constants import cache_dir
from ...core.models import AppEntry
from ..system.desktop import DesktopShortcutService
from ..system.gsmtc import GSMTCService

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000


class AppNotFoundError(RuntimeError):
    pass


class AppLaunchError(RuntimeError):
    pass


@dataclass(slots=True)
class KnownApp:
    name: str
    aliases: list[str]
    candidates: list[str] = field(default_factory=list)
    uri: str = ""
    args: list[str] = field(default_factory=list)
    kind: str = "app"
    browser: bool = False


def _expand(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path)))


def _first_existing(candidates: list[str]) -> Path | None:
    for candidate in candidates:
        expanded = _expand(candidate)
        matches = glob.glob(str(expanded))
        for match in matches:
            path = Path(match)
            if path.is_file():
                return path
    return None


def _registry_value(root: int, subkey: str, value: str) -> str:
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as key:
            data, _ = winreg.QueryValueEx(key, value)
            return str(data)
    except (OSError, ImportError):
        return ""


KNOWN_APPS: list[KnownApp] = [
    KnownApp(
        "steam",
        ["стим", "стем", "стиам", "steam", "паровой"],
        [
            r"%ProgramFiles(x86)%\Steam\steam.exe",
            r"%ProgramFiles%\Steam\steam.exe",
        ],
        uri="steam://open/main",
    ),
    KnownApp(
        "discord",
        ["дискорд", "discord"],
        [
            r"%LOCALAPPDATA%\Discord\Update.exe",
            r"%LOCALAPPDATA%\Discord\app-*\Discord.exe",
        ],
        args=["--processStart", "Discord.exe"],
    ),
    KnownApp(
        "cs2",
        [
            "кс2",
            "кэс два",
            "кэсс два",
            "кесс два",
            "контр страйк два",
            "counter strike 2",
            "counter-strike 2",
            "cs2",
            "каэс гоу",
            "кс гоу",
            "cs go",
            "кс го",
        ],
        uri="steam://rungameid/730",
    ),
    KnownApp(
        "project_zomboid",
        [
            "проджект зомбоид",
            "project zomboid",
            "project-zomboid",
            "зомбоид",
            "проджект сам будет",
            "сам будет",
        ],
        uri="steam://rungameid/108600",
    ),
    KnownApp(
        "telegram",
        ["телеграм", "telegram", "телега", "тг"],
        [
            r"%APPDATA%\Telegram Desktop\Telegram.exe",
            r"%ProgramFiles%\Telegram Desktop\Telegram.exe",
            r"%LOCALAPPDATA%\Programs\Telegram Desktop\Telegram.exe",
        ],
    ),
    KnownApp(
        "chrome",
        ["хром", "chrome", "гугл хром"],
        [
            r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
            r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
        ],
        browser=True,
    ),
    KnownApp(
        "edge",
        ["эдж", "edge", "microsoft edge"],
        [
            r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
            r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
        ],
        browser=True,
    ),
    KnownApp(
        "firefox",
        ["фаерфокс", "firefox", "лиса"],
        [
            r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
            r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
        ],
        browser=True,
    ),
    KnownApp(
        "yandex",
        ["яндекс браузер", "yandex browser"],
        [
            r"%LOCALAPPDATA%\Yandex\YandexBrowser\Application\browser.exe",
            r"%ProgramFiles(x86)%\Yandex\YandexBrowser\Application\browser.exe",
        ],
        browser=True,
    ),
    KnownApp(
        "yandex_music",
        ["яндекс музыка", "yandex music", "яндекс-музыка", "музыка"],
        [
            r"%LOCALAPPDATA%\Yandex\YandexMusic\YandexMusic.exe",
            r"%LOCALAPPDATA%\Programs\YandexMusic\YandexMusic.exe",
            r"%LOCALAPPDATA%\YandexMusic\YandexMusic.exe",
            r"%PROGRAMFILES%\Yandex\YandexMusic\YandexMusic.exe",
        ],
        uri="https://music.yandex.ru",
    ),
    KnownApp(
        "obs",
        ["obs", "обс", "обс студио", "obs studio"],
        [
            r"%ProgramFiles%\obs-studio\bin\64bit\obs64.exe",
            r"%ProgramFiles(x86)%\obs-studio\bin\32bit\obs32.exe",
        ],
    ),
    KnownApp(
        "vscode",
        ["vs code", "vscode", "код", "visual studio code"],
        [
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"%ProgramFiles%\Microsoft VS Code\Code.exe",
            r"%ProgramFiles(x86)%\Microsoft VS Code\Code.exe",
        ],
    ),
    KnownApp(
        "notion",
        ["ноушн", "notion"],
        [
            r"%LOCALAPPDATA%\Programs\Notion\Notion.exe",
            r"%PROGRAMFILES%\Notion\Notion.exe",
        ],
    ),
]


class AppManager:
    def __init__(self, apps_repo=None, config_provider: Callable[[], Any] | None = None) -> None:
        self.apps_repo = apps_repo
        self.config_provider = config_provider
        self._detected: dict[str, Path] | None = None
        self._detected_at = 0.0
        self.gsmtc = GSMTCService()

    # ------------------------------------------------------------------
    # Discovery.
    # ------------------------------------------------------------------
    def _known(self, name: str) -> KnownApp | None:
        normalized = name.strip().casefold()
        for app in KNOWN_APPS:
            if normalized == app.name.casefold() or normalized in {alias.casefold() for alias in app.aliases}:
                return app
        return None

    def _user_apps(self) -> list[AppEntry]:
        if self.apps_repo is None:
            return []
        try:
            return self.apps_repo.list()
        except Exception:
            return []

    def all_aliases(self) -> list[str]:
        values: list[str] = []
        for app in KNOWN_APPS:
            values.extend([app.name, *app.aliases])
        for app in self._user_apps():
            values.extend([app.name, *app.aliases])
        return list(dict.fromkeys(values))

    def detect(self, force: bool = False) -> dict[str, Path]:
        if self._detected is not None and not force and time.monotonic() - self._detected_at < 30:
            return self._detected
        result: dict[str, Path] = {}
        for app in KNOWN_APPS:
            path = self._resolve_known(app)
            if path is not None:
                result[app.name] = path
        for entry in self._user_apps():
            if entry.path and Path(os.path.expandvars(entry.path)).is_file():
                result[entry.name] = Path(os.path.expandvars(entry.path))
        self._detected = result
        self._detected_at = time.monotonic()
        return result

    def _resolve_known(self, app: KnownApp) -> Path | None:
        candidates = list(app.candidates)
        if app.name == "steam":
            steam_path = _registry_value(
                0x80000001, r"Software\Valve\Steam", "SteamPath"  # HKCU
            ) or _registry_value(0x80000002, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")  # HKLM
            if steam_path:
                candidates.insert(0, str(Path(steam_path) / "steam.exe"))
        if app.name == "yandex":
            yb = _registry_value(
                0x80000001, r"Software\Yandex\YandexBrowser\BLBeacon", "version"
            )
            del yb
        return _first_existing(candidates)

    def installed(self) -> list[dict[str, Any]]:
        found = self.detect(force=True)
        rows: list[dict[str, Any]] = []
        for name, path in sorted(found.items()):
            known = self._known(name)
            rows.append(
                {
                    "name": name,
                    "path": str(path),
                    "kind": known.kind if known else "user",
                    "browser": bool(known and known.browser),
                }
            )
        return rows

    # ------------------------------------------------------------------
    # Browsers.
    # ------------------------------------------------------------------
    def browsers(self) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for app in KNOWN_APPS:
            if not app.browser:
                continue
            path = self._resolve_known(app)
            if path:
                rows.append({"name": app.name, "path": str(path)})
        return rows

    def default_browser(self) -> str:
        if sys.platform != "win32":
            return ""
        prog_id = _registry_value(
            0x80000001,
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice",
            "ProgId",
        ).casefold()
        mapping = {
            "chromehtml": "chrome",
            "mseedgehtml": "edge",
            "firefoxurl": "firefox",
            "yandexbrowser": "yandex",
        }
        for key, name in mapping.items():
            if key in prog_id:
                return name
        return ""

    def open_url(
        self,
        url: str,
        browser: str | None = None,
        new_window: bool = False,
        app_mode: bool = False,
    ) -> str:
        if not re.match(r"^https?://", url, re.IGNORECASE):
            raise AppLaunchError("Можно открывать только http:// и https:// ссылки")
        browsers = self.browsers()
        target = (browser or "").strip()
        if not target and self.config_provider is not None:
            try:
                target = self.config_provider().integrations.default_browser
            except Exception:
                target = ""
        if target:
            selected = next((item for item in browsers if item["name"] == target), None)
            if selected is None:
                # Allow an explicit path from settings.
                if Path(os.path.expandvars(target)).is_file():
                    selected = {"name": "custom", "path": target}
            if selected:
                try:
                    args = [selected["path"]]
                    name = selected.get("name", "")
                    if app_mode and name in {"chrome", "edge", "yandex"}:
                        args.append(f"--app={url}")
                    else:
                        if new_window:
                            args.append("-new-window" if name == "firefox" else "--new-window")
                        args.append(url)
                    subprocess.Popen(args, creationflags=CREATE_NO_WINDOW)
                    return url
                except OSError as exc:
                    log.warning("Не удалось открыть выбранный браузер: %s", exc)
        try:
            if new_window:
                webbrowser.open_new(url)
            else:
                webbrowser.open(url, new=2)
            return url
        except Exception as exc:
            raise AppLaunchError(f"Не удалось открыть ссылку: {exc}") from exc

    # ------------------------------------------------------------------
    # Launch.
    # ------------------------------------------------------------------
    def resolve(self, name: str) -> tuple[Path | None, list[str], str]:
        name = name.strip()
        if not name:
            raise AppNotFoundError("Не указано приложение")
        entry = None
        if self.apps_repo is not None:
            try:
                entry = self.apps_repo.find(name)
            except Exception:
                entry = None
        if entry and entry.path:
            path = Path(os.path.expandvars(entry.path))
            if path.is_file():
                return path, [], entry.working_dir
        known = self._known(name)
        if known:
            path = self._resolve_known(known)
            if path:
                return path, list(known.args), ""
            if known.uri:
                return None, [], known.uri
        direct = Path(os.path.expandvars(name.strip('"')))
        if direct.is_file() and direct.suffix.casefold() in {".exe", ".lnk"}:
            return direct, [], ""
        # Existing scenarios may store a path without the .exe suffix.
        if not direct.is_file():
            for suffix in (".exe", ".lnk"):
                candidate = Path(str(direct) + suffix)
                if candidate.is_file():
                    return candidate, [], ""
        which = shutil.which(name)
        if which and Path(which).suffix.casefold() == ".exe":
            return Path(which), [], ""
        # Desktop shortcuts are the most common way users launch games and
        # apps.  Resolve them by label (including Russian spoken aliases).
        try:
            shortcut = DesktopShortcutService().find(name)
            if shortcut is not None:
                return Path(shortcut["path"]), [], ""
        except Exception:
            log.debug("Desktop shortcut lookup failed", exc_info=True)
        raise AppNotFoundError(
            f"Приложение «{name}» не найдено. Добавьте путь к .exe в настройках → Интеграции."
        )

    def launch(self, name: str, args: list[str] | None = None, working_dir: str = "") -> tuple[str, dict[str, Any]]:
        # Never spawn a second steam.exe: a duplicate client shows a registry
        # write error when the real client is already running. The URI hands
        # off to the existing Steam instance (or starts it if needed).
        known = self._known(name)
        if known is not None and known.name == "steam" and known.uri:
            # Prefer an existing window: launching steam.exe or even the URI
            # while Steam is already running can spawn a duplicate client,
            # which shows the "registry path is not writable" error.
            if self._focus_window(("steam",)):
                return "Steam уже запущен.", {"already_running": True}
            if self._steam_running() or self._process_running("steam.exe"):
                return "Steam уже запущен.", {"already_running": True}
            try:
                os.startfile(known.uri)  # type: ignore[attr-defined]
                return "Открываю Steam.", {"uri": known.uri}
            except OSError:
                log.debug("Steam URI launch failed, falling back to steam.exe", exc_info=True)
        path, default_args, configured_cwd = self.resolve(name)
        if path is None and configured_cwd.startswith(("steam://", "http://", "https://")):
            try:
                os.startfile(configured_cwd)  # type: ignore[attr-defined]
            except OSError as exc:
                raise AppLaunchError(f"Не удалось открыть «{name}»: {exc}") from exc
            return f"Открываю {name}.", {"uri": configured_cwd}
        if path is None:
            known = self._known(name)
            if known and known.uri:
                try:
                    os.startfile(known.uri)  # type: ignore[attr-defined]
                except OSError as exc:
                    raise AppLaunchError(f"Не удалось открыть «{name}»: {exc}") from exc
                return f"Открываю {name}.", {"uri": known.uri}
            raise AppNotFoundError(f"Приложение «{name}» не найдено.")
        if not path.exists():
            raise AppNotFoundError(f"Файл приложения не найден: {path}")
        if path.suffix.casefold() not in {".exe", ".lnk", ".url"}:
            raise AppLaunchError("Dekstor запускает только .exe, .lnk и .url файлы.")
        if path.suffix.casefold() in {".lnk", ".url"}:
            try:
                os.startfile(str(path))  # type: ignore[attr-defined]
            except OSError as exc:
                raise AppLaunchError(f"Не удалось открыть ярлык «{name}»: {exc}") from exc
            return f"Запускаю {name}.", {"path": str(path)}
        command = [str(path), *(args or default_args)]
        cwd = working_dir or configured_cwd or str(path.parent)
        try:
            subprocess.Popen(command, cwd=cwd, creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            raise AppLaunchError(f"Не удалось запустить «{name}»: {exc}") from exc
        return f"Запускаю {name}.", {"path": str(path), "pid": None}

    def open_project(self, path: str) -> tuple[str, dict[str, Any]]:
        target = Path(os.path.expandvars(os.path.expanduser(path.strip('"'))))
        if not target.exists():
            raise AppLaunchError(f"Проект не найден: {target}")
        known = next(app for app in KNOWN_APPS if app.name == "vscode")
        code = self._resolve_known(known)
        if code is None:
            raise AppNotFoundError("VS Code не найден. Установите Code.exe или укажите путь в настройках.")
        try:
            subprocess.Popen([str(code), str(target)], cwd=str(target.parent), creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            raise AppLaunchError(f"Не удалось открыть VS Code: {exc}") from exc
        return f"Открываю проект в VS Code: {target}", {"path": str(target)}

    # ------------------------------------------------------------------
    # App-specific actions.
    # ------------------------------------------------------------------
    def action(self, app: str, action: str, **params: Any) -> tuple[str, dict[str, Any]]:
        app_name = app.strip().casefold()
        action = action.strip().casefold()
        if app_name in {"steam", "стим"}:
            if action == "run_game":
                app_id = re.sub(r"\D", "", str(params.get("app_id", "")))
                if not app_id:
                    raise AppLaunchError("Укажите числовой Steam AppID")
                uri = f"steam://rungameid/{app_id}"
                os.startfile(uri)  # type: ignore[attr-defined]
                return f"Запускаю игру Steam #{app_id}.", {"uri": uri}
            if action == "search_game":
                query = str(params.get("query", "")).strip()
                url = f"https://store.steampowered.com/search/?term={query}"
                webbrowser.open(url, new=2)
                return "Открываю поиск игры в Steam.", {"url": url}
            raise AppLaunchError(f"Неизвестное действие Steam: {action}")
        if app_name in {"obs", "обс"}:
            return self._obs_action(action)
        if app_name in {"discord", "дискорд"}:
            return self._hotkey_action(action, params)
        if app_name in {"yandex_music", "яндекс музыка", "yandex music", "музыка"}:
            if action in {"play_pause", "pause", "play"}:
                media = self.gsmtc.action(action)
                if media.get("available"):
                    return self._media_status_message(media, "Переключаю воспроизведение."), {
                        "app": "yandex_music",
                        "gsmtc": True,
                    }
                self._media_key(0xB3)
                return "Переключаю воспроизведение Яндекс Музыки.", {"media": "play_pause", "app": "yandex_music"}
            if action == "next":
                media = self.gsmtc.action("next")
                if media.get("available"):
                    return self._media_status_message(media, "Следующий трек."), {"app": "yandex_music", "gsmtc": True}
                self._media_key(0xB0)
                return "Следующий трек.", {"media": "next", "app": "yandex_music"}
            if action == "previous":
                media = self.gsmtc.action("previous")
                if media.get("available"):
                    return self._media_status_message(media, "Предыдущий трек."), {"app": "yandex_music", "gsmtc": True}
                self._media_key(0xB1)
                return "Предыдущий трек.", {"media": "previous", "app": "yandex_music"}
            if action == "status":
                media = self.gsmtc.status()
                if media.get("available"):
                    return self._media_status_message(media, ""), {"app": "yandex_music", "gsmtc": True}
                return "Сейчас нет активного медиаплеера с поддержкой Windows GSMTC.", {"available": False}
            if action in {"open", "launch"}:
                message, data = self.launch("yandex_music")
                return message, data
            if action == "open_and_play":
                focused = self._focus_music_window()
                if not focused:
                    known = self._known("yandex_music")
                    installed_path = self._resolve_known(known) if known else None
                    if installed_path:
                        self.launch("yandex_music")
                    else:
                        selected_browser = ""
                        if self.config_provider is not None:
                            selected_browser = self.config_provider().integrations.default_browser
                        if not selected_browser:
                            selected_browser = self.default_browser()
                        self.open_url(
                            "https://music.yandex.ru",
                            browser=selected_browser or None,
                            new_window=True,
                            app_mode=True,
                        )
                    for _ in range(10):
                        time.sleep(0.7)
                        if self._focus_music_window():
                            focused = True
                            break
                time.sleep(1.2 if focused else 0.4)
                clicked = self._click_music_play() if focused else False
                media = self.gsmtc.action("play")
                if not clicked and not media.get("available"):
                    try:
                        self._media_key(0xB3)
                    except Exception:
                        pass
                message = (
                    "Яндекс Музыка: включаю воспроизведение."
                    if focused
                    else "Открыл Яндекс Музыку. Если браузер не начал воспроизведение, нажмите Play."
                )
                if media.get("available"):
                    message = self._media_status_message(media, message)
                return message, {"app": "yandex_music", "focused": focused, "gsmtc": bool(media.get("available"))}
            if action == "search":
                query = str(params.get("query", "")).strip()
                url = f"https://music.yandex.ru/search?text={query}"
                webbrowser.open(url, new=2)
                return "Ищу в Яндекс Музыке.", {"url": url}
            raise AppLaunchError(f"Неизвестное действие Яндекс Музыки: {action}")
        if app_name in {"vscode", "code", "vs code"} and action in {"open_project", "open"}:
            return self.open_project(str(params.get("path", "")))
        raise AppLaunchError(f"Для приложения «{app}» действие «{action}» не поддерживается")

    def _hotkey_action(self, action: str, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if action not in {"mute", "deafen", "play_pause"}:
            raise AppLaunchError(f"Неизвестное действие: {action}")
        combo = ""
        if self.config_provider is not None:
            config = self.config_provider()
            if action == "mute":
                combo = config.integrations.discord_mute_hotkey
            elif action == "deafen":
                combo = config.integrations.discord_deafen_hotkey
            else:
                combo = config.integrations.yandex_music_play_hotkey
        if action == "play_pause":
            self._media_key(0xB3)
            return "Переключаю воспроизведение.", {"media": "play_pause"}
        if not combo:
            raise AppLaunchError("Горячая клавиша приложения не настроена")
        try:
            import pyautogui

            keys = [part.strip() for part in combo.split("+") if part.strip()]
            pyautogui.hotkey(*keys)
        except Exception as exc:
            raise AppLaunchError(f"Не удалось отправить горячую клавишу: {exc}") from exc
        return f"Отправлена горячая клавиша {combo}.", {"hotkey": combo}

    @staticmethod
    def _steam_running() -> bool:
        """Steam publishes its live PID in HKCU; reading it avoids spawning a
        second client even when the window is hidden in the tray."""
        if sys.platform != "win32":
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as key:
                pid, _ = winreg.QueryValueEx(key, "pid")
            pid = int(pid)
            if pid <= 0:
                return False
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        except (OSError, ImportError, ValueError):
            return False

    @staticmethod
    def _process_running(image_name: str) -> bool:
        if sys.platform != "win32":
            return False
        try:
            result = subprocess.run(
                ["tasklist", "/NH"],
                capture_output=True,
                timeout=3,
                creationflags=CREATE_NO_WINDOW,
            )
            # tasklist writes OEM-encoded Russian output even when stdout is
            # redirected; text=True would raise UnicodeDecodeError on cp866.
            output = (result.stdout or b"").decode("cp866", errors="replace")
            return image_name.casefold() in output.casefold()
        except (OSError, subprocess.SubprocessError):
            return False

    @staticmethod
    def _focus_window(tokens: tuple[str, ...]) -> bool:
        try:
            import pygetwindow as gw
        except ImportError:
            return False
        try:
            for window in gw.getAllWindows():
                title = str(getattr(window, "title", "")).casefold()
                if not title or "ошибка" in title:
                    continue
                if any(token in title for token in tokens):
                    hwnd = getattr(window, "_hWnd", None)
                    if hwnd:
                        import ctypes

                        user32 = ctypes.windll.user32
                        user32.ShowWindow(hwnd, 9)
                        user32.SetForegroundWindow(hwnd)
                        user32.BringWindowToTop(hwnd)
                    return True
        except Exception:
            return False
        return False

    @staticmethod
    def _media_status_message(media: dict[str, Any], prefix: str) -> str:
        title = str(media.get("title") or "").strip()
        artist = str(media.get("artist") or "").strip()
        status = str(media.get("status") or "").strip()
        parts = [prefix] if prefix else []
        if title:
            parts.append(f"«{title}»" + (f" — {artist}" if artist else ""))
        if status:
            parts.append(f"({status})")
        return " ".join(parts) or "Медиаплеер найден."

    @staticmethod
    def _focus_music_window() -> bool:
        try:
            import pygetwindow as gw
        except ImportError:
            return False
        tokens = ("яндекс музыка", "yandex music", "music.yandex")
        try:
            import ctypes

            for window in gw.getAllWindows():
                title = str(getattr(window, "title", "")).casefold()
                if not title or not any(token in title for token in tokens):
                    continue
                try:
                    hwnd = getattr(window, "_hWnd", None)
                    if hwnd:
                        user32 = ctypes.windll.user32
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.SetForegroundWindow(hwnd)
                        user32.BringWindowToTop(hwnd)
                    else:
                        window.activate()
                    # A real click on the title bar bypasses Windows foreground
                    # lock, which often leaves the browser behind Dekstor.
                    try:
                        import pyautogui

                        pyautogui.click(
                            int(getattr(window, "left", 0) + getattr(window, "width", 800) / 2),
                            int(getattr(window, "top", 0) + 14),
                        )
                    except Exception:
                        pass
                    time.sleep(0.4)
                    return True
                except Exception:
                    # pygetwindow can raise on SetForegroundWindow even when
                    # the window was activated successfully (Windows returns 0).
                    try:
                        hwnd = getattr(window, "_hWnd", None)
                        if hwnd and ctypes.windll.user32.IsWindowVisible(hwnd):
                            return True
                    except Exception:
                        pass
                    continue
        except Exception:
            return False
        return False

    @staticmethod
    def _click_music_play() -> bool:
        """Click the large central play control in Yandex Music's app window."""
        try:
            import pygetwindow as gw
            import pyautogui
        except ImportError:
            return False
        for window in gw.getAllWindows():
            title = str(getattr(window, "title", "")).casefold()
            if not any(token in title for token in ("яндекс музыка", "yandex music", "music.yandex")):
                continue
            try:
                x = int(window.left + window.width * 0.706)
                y = int(window.top + window.height * 0.769)
                pyautogui.click(x, y)
                return True
            except Exception:
                continue
        return False

    @staticmethod
    def _media_key(vk: int) -> None:
        try:
            user32 = __import__("ctypes").windll.user32
            user32.keybd_event(vk, 0, 0, 0)
            user32.keybd_event(vk, 0, 2, 0)
        except Exception as exc:
            raise AppLaunchError(f"Не удалось отправить медиаклавишу: {exc}") from exc

    def _obs_action(self, action: str) -> tuple[str, dict[str, Any]]:
        if action not in {"start_recording", "stop_recording", "start_stream", "stop_stream"}:
            raise AppLaunchError(f"Неизвестное действие OBS: {action}")
        if self.config_provider is None:
            raise AppLaunchError("Настройки OBS недоступны")
        config = self.config_provider()
        password = config.integrations.obs_password
        try:
            from obswebsocket import obsws, requests
        except ImportError as exc:
            raise AppLaunchError(
                "Для управления OBS установите obs-websocket-py: pip install obs-websocket-py"
            ) from exc
        client = obsws(config.integrations.obs_host, config.integrations.obs_port, password)
        try:
            client.connect()
            methods = {
                "start_recording": requests.StartRecording,
                "stop_recording": requests.StopRecording,
                "start_stream": requests.StartStream,
                "stop_stream": requests.StopStream,
            }
            client.call(methods[action]())
        except Exception as exc:
            raise AppLaunchError(f"OBS WebSocket: {exc}. Проверьте, что OBS запущен и WebSocket включён.") from exc
        finally:
            try:
                client.disconnect()
            except Exception:
                pass
        labels = {
            "start_recording": "Запись OBS начата.",
            "stop_recording": "Запись OBS остановлена.",
            "start_stream": "Стрим OBS начат.",
            "stop_stream": "Стрим OBS остановлен.",
        }
        return labels[action], {"app": "obs", "action": action}

    def user_apps_payload(self) -> list[dict[str, Any]]:
        return [entry.model_dump(mode="json") for entry in self._user_apps()]

    def cache_icon(self, name: str) -> str:
        """Return a cache path placeholder; icon extraction is handled by the UI."""
        safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", name)
        return str(cache_dir() / "icons" / f"{safe}.png")
