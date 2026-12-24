"""V3 AI operator: one selected provider -> one high-level skill -> verification."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..constants import cache_dir
from ..integrations.system.automation import UIAutomationService
from .browser import BrowserController, BrowserError
from .desktop_input import send_key_combo
from .instant import InstantCommand, match_instant
from .planner import (
    PlanError,
    action_description,
    build_planner_messages,
    fallback_plan,
    parse_plan,
)
from .policy import PolicyDecision, evaluate_operator_action
from .profiles import AppProfiles, ProfileError
from .vision import (
    CloudVision,
    LocalVision,
    OperatorVisionError,
    capture_window,
    close_app_window,
    find_window,
    guard_window,
    open_app_by_name,
    press_key_in_window,
    reveal_window,
    type_text_in_window,
)

log = logging.getLogger(__name__)

ConfirmCallback = Callable[[str, str], Awaitable[bool]]


@dataclass(slots=True)
class OperatorResult:
    success: bool
    message: str
    steps: list[str] = field(default_factory=list)
    planner: str = ""
    action: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    latency_ms: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "message": self.message,
            "steps": list(self.steps),
            "planner": self.planner,
            "action": self.action,
            "latency_ms": self.latency_ms,
            "details": self.details,
        }


def _active_window_title() -> str:
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        return str(win32gui.GetWindowText(hwnd) or "") if hwnd else ""
    except Exception:
        return ""


def _desktop_dir() -> Path:
    """Real shell Desktop (OneDrive-redirected on this PC), not %USERPROFILE%\\Desktop."""
    try:
        import os
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "Desktop")
        return Path(os.path.expandvars(str(value)))
    except Exception:
        return Path.home() / "Desktop"


_OPEN_RESULT_RE = re.compile(
    r"(?:откр|перейд|нажм|кликн|ткн|выбер|открыть|перейти|нажать).{0,60}?"
    r"(?P<ord>перв|1|одн|втор|2|две|трет|3|четверт|4|пят|5|шест|6|седьм|7|восьм|8|девят|9|десят|10)"
    r".{0,35}?(?:ссылк|результат|сайт|страниц|выдач|пункт)",
    re.IGNORECASE | re.DOTALL,
)


def _open_result_index(text: str) -> int | None:
    """Parse «открой первую/третью ссылку» into a result index."""
    match = _OPEN_RESULT_RE.search(text or "")
    if not match:
        return None
    token = match.group("ord").casefold()
    if token.startswith("перв") or token in {"1", "одн"}:
        return 1
    if token.startswith("втор") or token in {"2", "две"}:
        return 2
    if token.startswith("трет") or token == "3":
        return 3
    if token.startswith("четверт") or token == "4":
        return 4
    if token.startswith("пят") or token == "5":
        return 5
    if token.startswith("шест") or token == "6":
        return 6
    if token.startswith("седьм") or token == "7":
        return 7
    if token.startswith("восьм") or token == "8":
        return 8
    if token.startswith("девят") or token == "9":
        return 9
    if token.startswith("десят") or token == "10":
        return 10
    return None


def _wants_youtube_first_video(text: str) -> bool:
    low = (text or "").casefold().replace("ё", "е")
    if "youtube" not in low and "ютуб" not in low:
        return False
    if not any(word in low for word in ("видео", "видио", "ролик", "watch")):
        return False
    return bool(re.search(r"(?:перв|1(?!\d)|одно|одно[её]|одну|одно[йе])", low))


def _title_has_youtube_video(title: str) -> bool:
    """True for a Chrome tab title like «Video name - YouTube - Google Chrome»."""
    low = (title or "").casefold()
    marker = re.search(r"(?:^|\s[-—–]\s+)(?:youtube|ютуб)(?:\s[-—–]\s+|$)", low)
    if marker is None:
        return False
    head = low[:marker.start()]
    head = re.sub(r"^\(\d+\)\s*", "", head).strip(" -—–•")
    return bool(head) and head not in {"youtube", "ютуб", "google chrome"}


def _clean_youtube_window_title(title: str) -> str:
    """Human title for chat: strip «(7)» and «- YouTube - Google Chrome» tails."""
    raw = str(title or "").strip()
    value = re.sub(r"^\(\d+\)\s*", "", raw)
    value = re.sub(
        r"(?:\s+[-—–]\s+(?:youtube|ютуб|google chrome|яндекс\s+браузер))+?\s*$",
        "", value, flags=re.IGNORECASE,
    )
    value = value.strip(" -—–•")
    return value or raw


def _find_existing_chrome_window(
    exclude_pids: set[int], *, title_hints: tuple[str, ...] = ()
) -> tuple[int, str] | None:
    """Find a visible Chrome/Yandex Browser window not owned by our browser."""
    try:
        import win32gui
        import win32process
    except Exception:
        return None
    matches: list[tuple[int, str, bool, int, bool]] = []
    try:
        foreground = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        foreground = 0

    def _callback(hwnd: int, _extra: Any) -> None:
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = str(win32gui.GetWindowText(hwnd) or "").strip()
            low = title.casefold()
            if not title or "dekstor" in low or "skydive" in low:
                return
            if title_hints and not any(hint in low for hint in title_hints):
                return
            if not any(key in low for key in ("google chrome", "yandex browser", "яндекс.браузер", "yandex —", "yandex -")):
                return
            _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
            if int(pid) in exclude_pids:
                return
            # Exclude leftover windows from Dekstor's own managed Chrome
            # profile (it has «browser-profile»/«DekstorV3Test» in cmdline).
            try:
                import psutil

                cmdline = " ".join(psutil.Process(int(pid)).cmdline()).casefold()
                if "browser-profile" in cmdline or "dekstorv3test" in cmdline:
                    return
            except Exception:
                pass
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            area = max(0, right - left) * max(0, bottom - top)
            iconic = bool(win32gui.IsIconic(hwnd))
            # A minimized window reports a tiny (-32000,-32000) rect; it is
            # still a valid existing Chrome window (real test: user's Chrome
            # was minimized and our helper skipped it, opening a new window).
            if not iconic and area < 20000:
                return
            matches.append((int(hwnd), title, iconic, area, int(hwnd) == foreground))
        except Exception:
            return

    win32gui.EnumWindows(_callback, None)
    if not matches:
        return None
    matches.sort(key=lambda item: (1 if item[2] else 0, 0 if item[4] else 1, -item[3]))
    return matches[0][0], matches[0][1]


def _focus_window_hwnd(hwnd: int) -> None:
    try:
        import win32con
        import win32gui

        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        try:
            win32gui.BringWindowToTop(hwnd)
        except Exception:
            pass
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
    except Exception:
        log.debug("focus existing Chrome failed", exc_info=True)


def _safe_user_path(raw: str) -> Path:
    """Resolve a path and restrict file operations to the user's own folders."""
    import os

    text = os.path.expandvars(str(raw or "").strip().strip('"'))
    if not text:
        raise OperatorVisionError("Не указан путь к файлу/папке.")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.home() / path
    resolved = path.resolve()
    home = Path.home().resolve()
    try:
        resolved.relative_to(home)
    except ValueError as exc:
        raise OperatorVisionError("Файловые операции разрешены только внутри папки пользователя.") from exc
    low = str(resolved).casefold()
    blocked = (
        "\\appdata\\", "\\.ssh", "\\.gnupg", "\\deepseek-harness\\",
        "\\.v3install", "\\programs\\dekstorv3test", "\\documents\\deepseek",
    )
    if any(part in low for part in blocked) or resolved == home:
        raise OperatorVisionError("Эта папка защищена от файловых операций ИИ.")
    return resolved


def _recycle_path(path: Path) -> None:
    """Delete a file/folder to the Windows Recycle Bin (recoverable)."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    source = ctypes.create_unicode_buffer(str(path) + "\0", len(str(path)) + 2)
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = 3  # FO_DELETE
    op.pFrom = ctypes.cast(source, wintypes.LPCWSTR)
    op.pTo = None
    # FOF_ALLOWUNDO (recycle) + FOF_NOCONFIRMATION (our own UI confirmation
    # already happened) + FOF_SILENT + FOF_NOERRORUI
    op.fFlags = 0x40 | 0x10 | 0x4 | 0x400
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0 or op.fAnyOperationsAborted:
        raise OperatorVisionError(f"Не удалось переместить в Корзину (код {result}).")


class V3Operator:
    """Single-brain operator for the experimental V3 build.

    Provider ``deepseek`` uses only DeepSeek for planning; ``local`` uses only
    Ollama.  ``hybrid`` is an explicit mode (DeepSeek plans; local vision may be
    used by future skills) and is not a hidden fallback.  Deterministic skill
    fallback is used only when the selected provider returns an unparseable
    plan, never when it is unavailable.
    """

    def __init__(
        self,
        *,
        config_provider: Callable[[], Any],
        deepseek: Any,
        ollama: Any,
        vision: Any | None = None,
        automation: UIAutomationService | None = None,
        browser: BrowserController | None = None,
    ) -> None:
        self._config = config_provider
        self._goal = ""
        self.deepseek = deepseek
        self.ollama = ollama
        self.vision = vision
        self.automation = automation or UIAutomationService()
        self._browser = browser
        self._external_chrome_search: dict[str, Any] | None = None
        self._profiles: AppProfiles | None = None
        self._closed = False

    # --------------------------------------------------------------- helpers
    def _operator_config(self) -> Any:
        return self._config().operator

    def _planner_name(self, provider: str) -> str:
        return "v3:" + ("ollama" if provider == "local" else provider)

    def _get_browser(self) -> BrowserController:
        if self._browser is None:
            op = self._operator_config()
            profile = (getattr(op, "browser_profile", "") or "").strip()
            profile_dir = Path(profile).expanduser() if profile else cache_dir() / "browser-profile"
            self._browser = BrowserController(profile_dir, engine=getattr(op, "web_engine", "google"))
        else:
            self._browser.engine = getattr(self._operator_config(), "web_engine", self._browser.engine)
        return self._browser

    async def _find_external_chrome(self) -> tuple[int, str] | None:
        exclude: set[int] = set()
        if self._browser is not None:
            proc = getattr(self._browser, "_proc", None)
            if proc is not None:
                try:
                    exclude.add(int(proc.pid))
                except Exception:
                    pass
        return await asyncio.to_thread(_find_existing_chrome_window, exclude)

    async def _find_external_youtube(self) -> tuple[int, str] | None:
        """Find a visible/minimized user Chrome window with a YouTube tab."""
        exclude: set[int] = set()
        if self._browser is not None:
            proc = getattr(self._browser, "_proc", None)
            if proc is not None:
                try:
                    exclude.add(int(proc.pid))
                except Exception:
                    pass
        return await asyncio.to_thread(
            _find_existing_chrome_window, exclude, title_hints=("youtube",)
        )

    def _effective_engine(self, engine: str = "") -> str:
        goal = (self._goal or "").casefold()
        if "яндекс" in goal or "yandex" in goal:
            return "yandex"
        return str(engine or getattr(self._operator_config(), "web_engine", "google") or "google")

    @staticmethod
    def _search_url(query: str, engine: str) -> str:
        from urllib.parse import quote_plus

        if engine.casefold().startswith("yandex"):
            return "https://yandex.ru/search/?text=" + quote_plus(query)
        return "https://www.google.com/search?q=" + quote_plus(query) + "&hl=ru&num=10"

    async def _existing_chrome_navigate(self, url: str, *, wait: float = 2.6) -> dict[str, Any] | None:
        """Open a URL in a new tab of the user's already-open Chrome window."""
        found = await self._find_external_chrome()
        if found is None:
            return None
        from .desktop_input import send_key_combo, send_unicode_text

        hwnd, title = found
        await asyncio.to_thread(_focus_window_hwnd, hwnd)
        await asyncio.sleep(0.5)
        try:
            import win32gui

            if int(win32gui.GetForegroundWindow() or 0) != int(hwnd):
                # Windows may deny SetForegroundWindow for a background
                # process; reveal_window uses the same path as open_app.
                restored = await asyncio.to_thread(reveal_window, title)
                await asyncio.sleep(0.5)
                if restored is not None:
                    hwnd, title = restored
            if int(win32gui.GetForegroundWindow() or 0) != int(hwnd):
                log.warning("Existing Chrome window %r is not foreground; using managed browser", title)
                return None
        except Exception:
            pass
        await asyncio.to_thread(send_key_combo, "ctrl+t")
        await asyncio.sleep(0.7)
        await asyncio.to_thread(send_key_combo, "ctrl+l")
        await asyncio.sleep(0.25)
        await asyncio.to_thread(send_unicode_text, url)
        await asyncio.sleep(0.35)
        await asyncio.to_thread(send_key_combo, "enter")
        await asyncio.sleep(wait)
        try:
            import win32gui

            new_title = str(win32gui.GetWindowText(hwnd) or title)
        except Exception:
            new_title = title
        log.info("V3 existing Chrome navigate: %s → %r", url, new_title[:120])
        return {"hwnd": hwnd, "title": new_title, "old_title": title, "url": url, "existing_chrome": True}

    async def _existing_chrome_click(self, description: str, title: str, hwnd: int, *, wait: float = 2.8) -> dict[str, Any]:
        cv = self._get_cloud_vision()
        located = await cv.locate(description, window=title)
        clicked = await cv.click_located(located)
        await asyncio.sleep(wait)
        try:
            import win32gui

            new_title = str(win32gui.GetWindowText(hwnd) or title)
        except Exception:
            new_title = title
        return {
            "found": True,
            "x": clicked.get("x"),
            "y": clicked.get("y"),
            "label": clicked.get("label"),
            "title": new_title,
            "old_title": title,
            "hwnd": hwnd,
            "existing_chrome": True,
        }

    async def _youtube_video_ordinal_scroll(
        self, index: int, hwnd: int, title: str, word: str
    ) -> dict[str, Any]:
        """Find the Nth ordinary YouTube video card by scrolling and counting.

        The 2nd–5th cards are usually visible and are clicked directly.  For
        the 6th+ card (user report 22.12) we start at the top of the page,
        ask CloudVision for the visible ordinary video cards in reading
        order, accumulate them across downward scrolls, and click the Nth
        card once it becomes visible.  Ads, Shorts and playlists are ignored.
        """
        import win32gui

        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        # Start from the top of the YouTube page so ordinal counting is stable.
        # Use keyboard scrolling: in live 22:42 the mouse-wheel SendInput path
        # from the V3 operator did not move the Chrome page at all, while
        # keyboard input (Shift+N in the same window) is proven to work.
        for combo in ("ctrl+home", "home"):
            await asyncio.to_thread(send_key_combo, combo)
            await asyncio.sleep(0.5)
        await asyncio.sleep(1.0)
        cv = self._get_cloud_vision()
        # Multi-card coordinate JSON made the cloud VLM return an empty body;
        # asking only for the titles in reading order works reliably.  We then
        # locate the chosen title with the normal single-element CloudVision
        # locate(), which also gives exact screen coordinates.
        question = (
            "Перечисли ВСЕ видимые на этом скриншоте YouTube обычные видеокарточки "
            "в порядке чтения: сверху вниз, слева направо. Не включай рекламу, Shorts, "
            "плейлисты, баннеры и кнопки. Верни JSON: "
            '{"cards":["заголовок 1","заголовок 2"]}'
        )
        seen_keys: list[str] = []
        seen_titles: list[str] = []
        from .vision import _parse_json_object

        for screen in range(9):
            data: dict[str, Any] = {}
            # deepseek-flash intermittently returns an empty completion for
            # this multimodal JSON request (verified standalone: same
            # screenshot — empty, then valid JSON on a later call).  Retry
            # enough times instead of failing on two consecutive empties.
            for attempt in range(5):
                # Use _ask directly: CloudVision.ask() adds a generic wrapper
                # that made deepseek-flash return an EMPTY body for this
                # multi-title prompt (live 22:29–22:36).  The concise prompt
                # alone returns valid JSON reliably.
                await asyncio.to_thread(_focus_window_hwnd, hwnd)
                await asyncio.sleep(0.35)
                shot = capture_window(title)
                raw = await cv._ask(shot, question)
                try:
                    data = _parse_json_object(raw)
                    break
                except Exception as exc:
                    log.warning("YouTube cards vision parse attempt %d failed: %s (raw=%r)", attempt + 1, exc, str(raw)[:200])
                    await asyncio.sleep(1.0)
            else:
                raise OperatorVisionError("Vision не вернула список видеокарточек YouTube.")
            cards = data.get("cards") if isinstance(data, dict) else None
            target_title = ""
            for card in cards or []:
                card_title = str(
                    card.get("title") if isinstance(card, dict) else (card or "")
                ).strip()
                if not card_title:
                    continue
                key = " ".join(card_title.casefold().split())
                if key in seen_keys:
                    continue
                seen_keys.append(key)
                seen_titles.append(card_title)
                if len(seen_keys) == index:
                    target_title = card_title
            if target_title:
                clicked = await self._existing_chrome_click(
                    f"видеокарточка обычного видео с заголовком «{target_title[:70]}»",
                    title, hwnd, wait=3.0,
                )
                new_title = str(clicked.get("title") or "")
                if new_title != title and "youtube" in new_title.casefold():
                    return {
                        "existing_chrome": True, "method": "cards+scroll",
                        "index": index, "hwnd": hwnd, "old_title": title,
                        "title": new_title, "seen_titles": seen_titles[:index],
                    }
                raise OperatorVisionError(
                    f"Нашёл {word} видео, но после клика заголовок ролика не сменился."
                )
            # PageDown scrolls roughly one screen; the overlap keeps the card
            # order continuous between vision snapshots.
            await asyncio.to_thread(send_key_combo, "pagedown")
            await asyncio.sleep(1.2)
        raise OperatorVisionError(
            f"Не удалось найти {word} видео на странице YouTube после прокрутки."
        )

    def _get_profiles(self) -> AppProfiles:
        if self._profiles is None:
            self._profiles = AppProfiles(automation=self.automation, vision=self.vision)
        return self._profiles

    def _get_cloud_vision(self) -> CloudVision:
        return CloudVision(self.deepseek)

    def _context(self, target: str = "") -> str:
        op = self._operator_config()
        lines = [
            f"Активное окно: «{_active_window_title() or 'не определено'}»",
            f"Целевое окно пользователя: «{target or 'не определено'}»",
            f"Режим оператора: {getattr(op, 'mode', 'manage')}",
        ]
        return "\n".join(lines)

    async def _plan_with_provider(
        self, goal: str, *, target: str = ""
    ) -> tuple[dict[str, Any], str, bool]:
        op = self._operator_config()
        provider = str(getattr(op, "provider", "deepseek") or "deepseek").casefold()
        if provider not in {"deepseek", "local", "hybrid"}:
            provider = "deepseek"
        messages = build_planner_messages(goal, context=self._context(target))
        if provider == "local":
            model = str(getattr(self._config().ai, "ollama_model", "") or "gemma4:e2b")
            raw = await self.ollama.complete(messages, model=model, max_tokens=500)
            planner = "v3:ollama"
        else:
            # DeepSeek-only and the planning part of explicit hybrid use DeepSeek.
            model = str(getattr(self._config().ai, "model", "") or "deepseek-chat")
            raw = await self.deepseek.complete(messages, model=model, max_tokens=1536)
            planner = "v3:deepseek" if provider == "deepseek" else "v3:hybrid:deepseek"
        try:
            plan = parse_plan(raw)
            return plan, planner, False
        except PlanError as exc:
            log.warning("V3 planner returned unusable plan (%s): %s", planner, exc)
            fallback = fallback_plan(goal)
            if fallback:
                return fallback, planner + ":fallback", True
            raise PlanError(
                f"Планировщик {planner} вернул непригодный план ({exc})."
            ) from exc

    async def _execute(
        self,
        action: str,
        args: dict[str, Any],
        *,
        confirm: ConfirmCallback | None = None,
    ) -> tuple[bool, str, dict[str, Any], str]:
        """Return (success, message, details, step label)."""
        op = self._operator_config()
        engine = str(getattr(op, "web_engine", "google") or "google")
        if action == "browser_search":
            query = str(args.get("query") or "").strip()
            selected_engine = self._effective_engine(str(args.get("engine") or ""))
            # Prefer the user's already-open Chrome window: no new browser
            # window, no fresh profile.  The user asked for this explicitly
            # (2026-12-22).
            try:
                external = await self._existing_chrome_navigate(self._search_url(query, selected_engine), wait=2.4)
            except Exception as exc:
                external = None
                log.warning("Existing Chrome search failed (%s); using managed browser", exc)
            if external is not None:
                self._external_chrome_search = {
                    "query": query,
                    "engine": selected_engine,
                    "window": external["title"],
                    "hwnd": external["hwnd"],
                }
                return (
                    True,
                    f"Поиск: «{query}» — выполнен в уже открытом окне Chrome, страница выдачи открыта ({selected_engine}).",
                    {"query": query, "engine": selected_engine, "existing_chrome": True, "url": external["url"]},
                    "browser.search.existing",
                )
            found = await self._get_browser().search(query, selected_engine)
            count = int(found.get("results_count") or 0)
            message = (
                f"Поиск: «{query}». Найдено результатов: {count}. "
                "Управляемый браузер открыт на странице выдачи."
            )
            details = {"query": query, "url": found.get("url", ""), "results_count": count}
            return True, message, details, "browser.search"
        if action == "web_search_open_first":
            query = str(args.get("query") or "").strip()
            selected_engine = self._effective_engine(str(args.get("engine") or ""))
            try:
                external = await self._existing_chrome_navigate(self._search_url(query, selected_engine), wait=2.4)
            except Exception as exc:
                external = None
                log.warning("Existing Chrome search failed (%s); using managed browser", exc)
            if external is not None:
                try:
                    clicked = await self._existing_chrome_click(
                        "первая органическая ссылка результата поиска (заголовок первого результата, не реклама)",
                        external["title"],
                        external["hwnd"],
                    )
                    if clicked.get("title") != external["title"]:
                        self._external_chrome_search = None
                        message = (
                            f"Нашёл и открыл первый результат в уже открытом окне Chrome: "
                            f"«{clicked.get('title')}» — {selected_engine}."
                        )
                        return True, message, {"query": query, "existing_chrome": True, **clicked}, "browser.search_open_first.existing"
                except Exception as exc:
                    log.warning("Existing Chrome first-result click failed (%s); using managed browser", exc)
            found = await self._get_browser().search_open_first(query, selected_engine)
            message = (
                f"Нашёл и открыл первый результат: «{found.get('result_title') or found.get('title')}» — "
                f"{found.get('url')}"
            )
            return True, message, dict(found), "browser.search_open_first"
        if action == "browser_open_result":
            index = int(args.get("index") or 1)
            found = await self._get_browser().open_result(index, str(args.get("engine") or engine))
            message = f"Открыл результат №{index}: «{found.get('result_title') or found.get('title')}» — {found.get('url')}"
            return True, message, dict(found), f"browser.open_result[{index}]"
        if action == "browser_open_url":
            url = str(args.get("url") or "").strip()
            if not url:
                raise BrowserError("Не указан URL.")
            if not url.casefold().startswith(("http://", "https://")):
                url = "https://" + url
            try:
                external = await self._existing_chrome_navigate(url, wait=2.6)
            except Exception as exc:
                external = None
                log.warning("Existing Chrome navigate failed (%s); using managed browser", exc)
            if external is not None:
                self._external_chrome_search = None
                return (
                    True,
                    f"Открыл в уже открытом окне Chrome: «{external['title']}» — {url}",
                    dict(external),
                    "browser.open_url.existing",
                )
            browser = self._get_browser()
            await browser.navigate(url)
            info = await browser._page_info()
            if not info.get("href"):
                raise BrowserError("Браузер не подтвердил открытие URL.")
            return (
                True,
                f"Открыл в управляемом браузере: «{info.get('title') or url}» — {info.get('href')}",
                dict(info),
                "browser.open_url",
            )
        if action == "youtube_first_video":
            try:
                home = await self._existing_chrome_navigate("https://www.youtube.com/", wait=3.0)
            except Exception as exc:
                home = None
                log.warning("Existing Chrome YouTube failed (%s); using managed browser", exc)
            if home is not None:
                self._external_chrome_search = None
                for desc, wait in (
                    ("первое большое видео (превью) на главной странице YouTube", 3.2),
                ):
                    try:
                        clicked = await self._existing_chrome_click(desc, home["title"], home["hwnd"], wait=wait)
                        new_title = str(clicked.get("title") or "")
                        if new_title and new_title != home["title"] and "youtube" in new_title.casefold():
                            return (
                                True,
                                f"Открыл первое видео на YouTube в уже открытом окне Chrome: «{new_title}».",
                                {"existing_chrome": True, "title": new_title, **clicked},
                                "youtube.first_video.existing",
                            )
                    except Exception as exc:
                        log.warning("Existing Chrome YouTube click failed (%s); trying results page", exc)
                try:
                    results_page = await self._existing_chrome_navigate(
                        "https://www.youtube.com/results?search_query=%D0%BD%D0%BE%D0%B2%D0%BE%D1%81%D1%82%D0%B8",
                        wait=2.6,
                    )
                except Exception as exc:
                    results_page = None
                    log.warning("Existing Chrome YouTube results failed (%s)", exc)
                if results_page is not None:
                    try:
                        clicked = await self._existing_chrome_click(
                            "первое видео в результатах поиска YouTube (первая карточка с превью)",
                            results_page["title"],
                            results_page["hwnd"],
                            wait=3.5,
                        )
                        new_title = str(clicked.get("title") or "")
                        if new_title and new_title != results_page["title"] and "youtube" in new_title.casefold():
                            return (
                                True,
                                f"Открыл первое видео на YouTube в уже открытом окне Chrome: «{new_title}».",
                                {"existing_chrome": True, "title": new_title, **clicked},
                                "youtube.first_video.existing",
                            )
                    except Exception as exc:
                        log.warning("Existing Chrome YouTube results click failed (%s); using managed browser", exc)
            found = await self._get_browser().youtube_first_video()
            message = f"Открыл первое видео на YouTube: «{found.get('video_title') or found.get('title')}» — {found.get('url')}"
            return True, message, dict(found), "youtube.first_video"
        if action == "youtube_video_by_index":
            # «Включи второе видео» is an ordinal choice in the current
            # YouTube page, NOT autoplay-next.  Work in the user's Chrome
            # window; never open a managed Chrome for this request.
            try:
                index = int(args.get("index") or 2)
            except (TypeError, ValueError):
                index = 2
            index = max(2, min(index, 10))
            existing_yt = None
            try:
                existing_yt = await self._find_external_youtube()
            except Exception as exc:
                log.warning("Existing Chrome YouTube detection failed: %s", exc)
            if existing_yt is None:
                raise OperatorVisionError(
                    "В уже открытом Chrome не найдено окно YouTube. "
                    "Открой YouTube и нужный список; новое окно Chrome не открываю."
                )
            hwnd, title = existing_yt
            await asyncio.to_thread(_focus_window_hwnd, hwnd)
            await asyncio.sleep(0.5)
            try:
                import win32gui

                if int(win32gui.GetForegroundWindow() or 0) != int(hwnd):
                    restored = await asyncio.to_thread(reveal_window, title)
                    await asyncio.sleep(0.5)
                    if restored is not None:
                        hwnd, title = restored
                if int(win32gui.GetForegroundWindow() or 0) != int(hwnd):
                    raise OperatorVisionError(
                        "Не удалось вывести окно YouTube на передний план; новое окно Chrome не открываю."
                    )
            except OperatorVisionError:
                raise
            except Exception:
                pass
            word = {
                2: "второе", 3: "третье", 4: "четвёртое", 5: "пятое",
                6: "шестое", 7: "седьмое", 8: "восьмое", 9: "девятое", 10: "десятое",
            }.get(index, f"видео №{index}")
            if index >= 6:
                # Sixth and later cards are normally below the fold: scroll
                # down, count visible ordinary video cards with CloudVision,
                # and click the target in the same Chrome window.
                found = await self._youtube_video_ordinal_scroll(index, hwnd, title, word)
                return (
                    True,
                    f"{word.capitalize()} видео: «{_clean_youtube_window_title(str(found.get('title') or ''))}».",
                    dict(found),
                    "youtube.video_by_index.scroll",
                )
            if _title_has_youtube_video(title):
                where = "в вертикальном списке рекомендаций справа от видеоплеера"
            else:
                where = "в основной сетке видеокарточек на открытой странице YouTube"
            description = (
                f"{word} по счёту обычное видео {where} — не реклама, не Shorts и не плейлист. "
                "Нажми на карточку этого видео, чтобы включить его в текущей вкладке."
            )
            try:
                clicked = await self._existing_chrome_click(description, title, hwnd, wait=3.2)
                nt = str(clicked.get("title") or "")
            except Exception as exc:
                log.warning("Existing Chrome YouTube ordinal click failed: %s", exc)
                clicked = None
                nt = ""
            if nt and nt != title and "youtube" in nt.casefold():
                return (
                    True,
                    f"{word.capitalize()} видео: «{_clean_youtube_window_title(nt)}».",
                    {"existing_chrome": True, "index": index, **clicked},
                    "youtube.video_by_index.existing",
                )
            raise OperatorVisionError(
                f"Не удалось включить {word} видео в уже открытом Chrome — "
                "заголовок ролика не сменился. Новое окно Chrome не открываю."
            )
        if action == "youtube_next_video":
            # The user usually has YouTube open in their own Chrome.  Never
            # launch the separate managed Chrome profile in that case: the
            # old code did exactly that, opening a new Chrome/YouTube window
            # instead of switching the video already on screen.
            existing_yt = None
            try:
                existing_yt = await self._find_external_youtube()
            except Exception as exc:
                log.warning("Existing Chrome YouTube detection failed: %s", exc)
            if existing_yt is not None:
                hwnd, title = existing_yt
                if not _title_has_youtube_video(title):
                    raise OperatorVisionError(
                        "В уже открытом Chrome не видно активного видео YouTube "
                        f"(окно «{title}»). Переключись на вкладку с видео; новое окно Chrome не открываю."
                    )
                await asyncio.to_thread(_focus_window_hwnd, hwnd)
                await asyncio.sleep(0.5)
                try:
                    import win32gui

                    if int(win32gui.GetForegroundWindow() or 0) != int(hwnd):
                        restored = await asyncio.to_thread(reveal_window, title)
                        await asyncio.sleep(0.5)
                        if restored is not None:
                            hwnd, title = restored
                    if int(win32gui.GetForegroundWindow() or 0) != int(hwnd):
                        raise OperatorVisionError(
                            "Не удалось вывести окно YouTube на передний план; новое окно Chrome не открываю."
                        )
                except OperatorVisionError:
                    raise
                except Exception:
                    pass
                # YouTube's native shortcut «Shift+N» switches to the next
                # video inside the current tab.  No new tab/window.
                await asyncio.to_thread(send_key_combo, "shift+n")
                new_title = title
                for _ in range(12):
                    await asyncio.sleep(0.5)
                    try:
                        import win32gui

                        new_title = str(win32gui.GetWindowText(hwnd) or title)
                    except Exception:
                        pass
                    if new_title != title and "youtube" in new_title.casefold():
                        break
                if new_title != title and "youtube" in new_title.casefold():
                    return (
                        True,
                        f"Следующее видео: «{_clean_youtube_window_title(new_title)}».",
                        {
                            "existing_chrome": True, "method": "shift+n",
                            "hwnd": hwnd, "old_title": title, "title": new_title,
                        },
                        "youtube.next_video.existing",
                    )
                # Keyboard shortcut can be ignored if page focus is elsewhere.
                # Fall back to clicking the player's Next button in the SAME
                # existing window via CloudVision; never start managed Chrome.
                try:
                    clicked = await self._existing_chrome_click(
                        "кнопка «Следующее видео» (Next) в нижней части видеоплеера YouTube, рядом со стрелкой воспроизведения",
                        title, hwnd, wait=3.0,
                    )
                    nt = str(clicked.get("title") or "")
                except Exception as exc:
                    log.warning("Existing Chrome YouTube next click failed: %s", exc)
                    clicked = None
                    nt = ""
                if nt and nt != title and "youtube" in nt.casefold():
                    return (
                        True,
                        f"Следующее видео: «{_clean_youtube_window_title(nt)}».",
                        {"existing_chrome": True, **clicked},
                        "youtube.next_video.existing.vision",
                    )
                raise OperatorVisionError(
                    "Не удалось переключить следующее видео в уже открытом Chrome — "
                    "страница YouTube не сменилась. Новое окно Chrome не открываю."
                )
            # No user Chrome with YouTube on screen: only now use the managed
            # profile.  If the user has Chrome open on another page, do not
            # open a second browser window for them.
            any_chrome = None
            try:
                any_chrome = await self._find_external_chrome()
            except Exception:
                pass
            if any_chrome is not None:
                raise OperatorVisionError(
                    "В уже открытом Chrome не найдено окно с видео YouTube. "
                    "Переключись на вкладку с видео; новое окно Chrome не открываю."
                )
            found = await self._get_browser().youtube_next_video()
            message = f"Включил следующее видео: «{found.get('title') or ''}» — {found.get('url')}"
            return True, message, dict(found), "youtube.next_video"
        if action == "discord_toggle_mic":
            state = str(args.get("state") or "toggle").casefold()
            if state not in {"on", "off", "toggle"}:
                state = "toggle"
            hotkey = str(getattr(op, "discord_mute_hotkey", "ctrl+shift+m") or "ctrl+shift+m")
            provider = str(getattr(op, "provider", "deepseek") or "deepseek").casefold()
            if provider == "deepseek":
                try:
                    found = await self._discord_toggle_by_mouse("mic", state)
                    return True, str(found.get("message")), dict(found), "discord.toggle_mic.vision"
                except Exception as exc:
                    log.warning("Discord mic mouse toggle failed: %s", exc)
                    raise OperatorVisionError(
                        f"Discord: не удалось выключить/включить микрофон мышью и зрением: {exc}"
                    ) from exc
            found = await self._get_profiles().discord_toggle_mic(hotkey=hotkey, state=state)
            return True, str(found.get("message") or "Discord: микрофон переключён."), dict(found), "discord.toggle_mic"
        if action == "discord_toggle_deafen":
            state = str(args.get("state") or "toggle").casefold()
            if state not in {"on", "off", "toggle"}:
                state = "toggle"
            hotkey = str(getattr(op, "discord_deafen_hotkey", "ctrl+shift+d") or "ctrl+shift+d")
            provider = str(getattr(op, "provider", "deepseek") or "deepseek").casefold()
            if provider == "deepseek":
                try:
                    found = await self._discord_toggle_by_mouse("deafen", state)
                    return True, str(found.get("message")), dict(found), "discord.toggle_deafen.vision"
                except Exception as exc:
                    log.warning("Discord deafen mouse toggle failed: %s", exc)
                    raise OperatorVisionError(
                        f"Discord: не удалось переключить наушники мышью и зрением: {exc}"
                    ) from exc
            found = await self._get_profiles().discord_toggle_deafen(hotkey=hotkey, state=state)
            return True, str(found.get("message") or "Discord: наушники переключены."), dict(found), "discord.toggle_deafen"
        if action == "tanks_launch_play":
            found = await self._get_profiles().tanks_launch_play(
                app_names=list(getattr(op, "tanks_app_names", []) or []),
                play_labels=list(getattr(op, "tanks_play_labels", []) or []),
                confirm=confirm,
            )
            return True, str(found.get("message") or "Танки: запуск."), dict(found), "tanks.launch_play"
        if action == "vision_click":
            description = str(args.get("description") or "").strip()
            if not description:
                raise OperatorVisionError("Не указано, какой элемент нажать.")
            window = str(args.get("window") or "").strip() or _active_window_title()
            if not window:
                raise OperatorVisionError("Не удалось определить активное окно для Vision-клика.")
            guard_window(window)
            provider = str(getattr(op, "provider", "deepseek") or "deepseek").casefold()
            if provider in {"local", "hybrid"}:
                # Local-only and explicit hybrid use local OCR/VLM only.
                if self.vision is None:
                    raise OperatorVisionError("Локальное зрение недоступно в этой сборке.")
                found = await LocalVision(self.vision).click(
                    description, window=window, confirm=confirm
                )
                message = str(found.get("message") or f"Нажал «{description}» (локальное зрение).")
                return True, message, dict(found), "vision.local_click"
            # DeepSeek-only: visual grounding is cloud DeepSeek; no local VLM call.
            found = await self._get_cloud_vision().click(
                description, window=window, double=bool(args.get("double"))
            )
            label = str(found.get("label") or description)
            message = (
                f"Нашёл и нажал «{label}» в окне «{found.get('window')}» "
                f"(координаты {found.get('x')},{found.get('y')})."
            )
            return True, message, dict(found), "vision.cloud_click"
        if action == "type_text":
            text = str(args.get("text") or "")
            if not text:
                raise OperatorVisionError("Не указан текст для ввода.")
            window = str(args.get("window") or "").strip() or _active_window_title()
            if not window:
                raise OperatorVisionError("Не удалось определить окно для ввода текста.")
            provider = str(getattr(self._operator_config(), "provider", "deepseek") or "deepseek").casefold()

            async def _vision_clicker(description: str, target_window: str) -> dict[str, Any]:
                guard_window(target_window)
                if provider in {"local", "hybrid"}:
                    if self.vision is None:
                        raise OperatorVisionError("Локальное зрение недоступно в этой сборке.")
                    return await LocalVision(self.vision).click(
                        description, window=target_window, confirm=None
                    )
                return await self._get_cloud_vision().click(description, window=target_window)

            found = await type_text_in_window(text, window=window, vision_clicker=_vision_clicker)
            verification = str(found.get("verification") or "")
            if verification.endswith("_com_verified"):
                message = (
                    f"Ввёл текст ({len(text)} симв.) в окно «{found.get('window') or window}» "
                    "и проверил его в документе/ячейке. Enter не нажимал."
                )
            elif verification in {"word_ribbon_paste", "excel_ribbon_paste"}:
                message = (
                    f"Вставил текст ({len(text)} симв.) в окно «{found.get('window') or window}» "
                    "кнопкой «Вставить» (мышь). Проверьте результат. Enter не нажимал."
                )
            elif verification == "clipboard_paste":
                message = (
                    f"Отправил текст ({len(text)} симв.) в окно «{found.get('window') or window}» "
                    "через буфер обмена. Автопроверка недоступна — проверьте, появился ли текст. "
                    "Enter не нажимал."
                )
            else:
                message = (
                    f"Ввёл текст ({len(text)} симв.) в окно «{found.get('window') or window}». "
                    "Enter не нажимал."
                )
            return True, message, dict(found), "text.type"
        if action == "press_key":
            key = str(args.get("key") or "").strip()
            if not key:
                raise OperatorVisionError("Не указана клавиша.")
            window = str(args.get("window") or "").strip() or _active_window_title()
            if not window:
                raise OperatorVisionError("Не удалось определить окно для нажатия клавиши.")
            found = await press_key_in_window(key, window=window)
            message = f"Нажал {key} в окне «{found.get('window') or window}»."
            return True, message, dict(found), "key.press"
        if action == "save_file":
            path = str(args.get("path") or args.get("file") or args.get("filename") or "").strip()
            window = str(args.get("window") or "").strip() or _active_window_title()
            saved = await self._save_office_file(path, window)
            return True, str(saved.get("message")), dict(saved), "file.save"
        if action == "wait_for_window":
            title = str(args.get("window") or args.get("title") or args.get("name") or "").strip()
            if not title:
                raise OperatorVisionError("Не указано название окна для ожидания.")
            try:
                timeout = float(args.get("timeout") or args.get("timeout_seconds") or 90.0)
            except (TypeError, ValueError):
                timeout = 90.0
            timeout = max(5.0, min(timeout, 180.0))
            started = time.monotonic()
            found = None
            while time.monotonic() - started < timeout:
                found = await asyncio.to_thread(find_window, title)
                if found is not None:
                    break
                await asyncio.sleep(1.0)
            if found is None:
                raise OperatorVisionError(f"Окно «{title}» не появилось за {int(timeout)} с.")
            elapsed = time.monotonic() - started
            message = f"Окно «{found[1]}» появилось через {elapsed:.1f} с."
            log.info("V3 wait_for_window: %r → %r after %.1fs", title, found[1], elapsed)
            return True, message, {"window": found[1], "hwnd": found[0], "elapsed": elapsed}, "wait.window"
        if action == "explorer_open":
            import subprocess

            raw_path = str(args.get("path") or args.get("folder") or "").strip()
            folder = _safe_user_path(raw_path) if raw_path else Path.home()
            if folder.is_file():
                folder = folder.parent
            if not folder.is_dir():
                raise OperatorVisionError(f"Папка не найдена: {folder}")
            subprocess.Popen(["explorer.exe", str(folder)])
            await asyncio.sleep(1.2)
            return True, f"Открыл папку в Проводнике: {folder}", {"path": str(folder)}, "explorer.open"
        if action == "file_list":
            path = _safe_user_path(str(args.get("path") or args.get("folder") or "").strip())
            if not path.is_dir():
                raise OperatorVisionError(f"Папка не найдена: {path}")
            entries = []
            for item in sorted(path.iterdir(), key=lambda p: p.name.casefold())[:200]:
                try:
                    entries.append({
                        "name": item.name,
                        "type": "folder" if item.is_dir() else "file",
                        "size": item.stat().st_size if item.is_file() else 0,
                    })
                except OSError:
                    continue
            names = ", ".join(item["name"] for item in entries[:15])
            return True, f"В папке «{path.name}» {len(entries)} объектов: {names}", {"path": str(path), "entries": entries}, "file.list"
        if action == "file_copy":
            import shutil

            src_raw = str(args.get("source") or args.get("src") or args.get("from") or args.get("path") or "").strip()
            dst_raw = str(args.get("destination") or args.get("dest") or args.get("to") or args.get("target") or "").strip()
            if not src_raw or not dst_raw:
                raise OperatorVisionError("Для копирования нужны source и destination.")
            source = _safe_user_path(src_raw)
            if not source.exists():
                raise OperatorVisionError(f"Источник не найден: {source}")
            destination = _safe_user_path(dst_raw)
            if destination.exists() and destination.is_dir():
                destination = destination / source.name
            elif dst_raw.endswith(("/", "\\")) or not destination.suffix:
                destination = destination / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                stem, suffix = destination.stem, destination.suffix
                counter = 1
                while destination.exists():
                    label = " (копия)" if counter == 1 else f" (копия {counter})"
                    destination = destination.with_name(f"{stem}{label}{suffix}")
                    counter += 1
            if source.is_dir():
                shutil.copytree(source, destination)
            else:
                shutil.copy2(source, destination)
            if not destination.exists():
                raise OperatorVisionError("Копия не появилась после копирования.")
            return True, f"Скопировал «{source.name}» → «{destination}» (как «копировать → вставить»).", {"source": str(source), "destination": str(destination)}, "file.copy"
        if action == "file_delete":
            path = _safe_user_path(str(args.get("path") or args.get("file") or args.get("folder") or "").strip())
            if not path.exists():
                raise OperatorVisionError(f"Файл/папка не найден: {path}")
            label = "папка" if path.is_dir() else "файл"
            await asyncio.to_thread(_recycle_path, path)
            if path.exists():
                raise OperatorVisionError("Объект всё ещё существует после удаления в Корзину.")
            return True, f"Удалил {label} «{path.name}» в Корзину (восстановимо).", {"path": str(path), "recycled": True}, "file.delete"
        if action == "uia_click":
            from .uia import UIAError, click_by_name

            name = str(args.get("name") or args.get("label") or args.get("text") or "").strip()
            if not name:
                raise OperatorVisionError("uia_click: не указано имя элемента UIA.")
            window = str(args.get("window") or "").strip() or _active_window_title()
            role = str(args.get("role") or "").strip()
            try:
                nth = int(args.get("nth") or args.get("index") or 1)
            except (TypeError, ValueError):
                nth = 1
            try:
                found = await asyncio.to_thread(click_by_name, name, window, role, nth)
            except UIAError as exc:
                raise OperatorVisionError(
                    f"UIA-клик не выполнен: {exc}. При необходимости используй vision_click по скриншоту."
                ) from exc
            message = (
                f"Нажал через UI Automation: {found.get('role')} «{found.get('name')}» "
                f"в окне «{found.get('window')}» (без угадывания координат)."
            )
            log.info("V3 uia_click: %r in %r → %s", name, found.get("window"), found)
            return True, message, dict(found), "uia.click"
        if action == "steam_launch_game":
            from .steam import (
                _steam_root,
                available_games_text,
                find_installed_game,
                launch_steam_game,
                list_installed_games,
            )

            name = str(args.get("name") or args.get("game") or args.get("title") or args.get("query") or "").strip()
            if not name:
                raise OperatorVisionError("Не указано название игры Steam.")
            games = await asyncio.to_thread(list_installed_games)
            game = await asyncio.to_thread(find_installed_game, name, games)
            if game is None:
                raise OperatorVisionError(
                    f"Установленная игра Steam «{name}» не найдена. "
                    f"Доступные: {available_games_text()}."
                )
            launched = await asyncio.to_thread(launch_steam_game, game)
            message = (
                f"Запускаю через Steam игру «{game['name']}» (AppID {game['appid']}). "
                "Steam принял команду запуска; загрузка игры может занять несколько секунд."
            )
            log.info("V3 steam_launch_game: %r → %r appid=%s", name, game["name"], game["appid"])
            return True, message, dict(launched), "steam.game"
        if action == "open_app":
            name = str(args.get("name") or "").strip()
            if not name:
                raise OperatorVisionError("Не указано приложение.")
            found = await open_app_by_name(name)
            low_name = name.casefold().replace("ё", "е")
            app_kind = ""
            if "word" in low_name or "ворд" in low_name:
                app_kind = "word"
            elif "excel" in low_name or "эксель" in low_name or "exel" in low_name:
                app_kind = "excel"
            # Real alpha.10 user test: Word opened on the start screen, Ctrl+N
            # did nothing, and the following text went nowhere.  When the task
            # asks to create/write, open the blank document via the start-screen
            # tile (the same mouse path that worked in alpha.7).
            if app_kind and self._wants_new_document():
                found = await self._ensure_office_document(app_kind, found)
            message = f"Открыл «{name}» — окно «{found.get('window')}»."
            return True, message, dict(found), "app.open"
        if action == "close_app":
            name = str(args.get("name") or "").strip()
            if not name:
                raise OperatorVisionError("Не указано приложение для закрытия.")
            found = await close_app_window(name)
            if found.get("closed"):
                message = f"Закрыл «{name}» (окно «{found.get('window')}»)."
            else:
                message = (
                    f"Отправил закрытие окну «{found.get('window')}». Оно ещё открыто — "
                    "возможно, ждёт сохранения файла или подтверждения."
                )
            return True, message, dict(found), "app.close"
        raise RuntimeError(f"Навык «{action}» не реализован в alpha.")

    def _wants_new_document(self) -> bool:
        low = (getattr(self, "_goal", "") or "").casefold().replace("ё", "е")
        return any(
            key in low
            for key in (
                "новый документ",
                "новой документ",
                "новую документ",
                "новый файл",
                "новую книгу",
                "новой книги",
                "пустую книгу",
                "созда",
                "напиши",
                "написать",
                "введи",
                "ввести",
                "текст",
            )
        )

    @staticmethod
    def _is_office_start(app_kind: str, title: str) -> bool:
        low = (title or "").casefold().strip()
        if app_kind == "word":
            return low in {"word", "microsoft word", "microsoft word (classic)"} or "добрый вечер" in low
        return low in {"excel", "microsoft excel"} or "открытие" in low

    async def _ensure_office_document(self, app_kind: str, found: dict[str, Any]) -> dict[str, Any]:
        name = "Word" if app_kind == "word" else "Excel"
        title = str(found.get("window") or "")
        if not self._is_office_start(app_kind, title):
            return found
        # Deterministic: Ctrl+N on Word/Excel start screen creates a blank
        # document without relying on vision-clicking the tile (alpha.32 live
        # test: the tile click missed and the planner got distracted by a
        # SmartScreen dialog).
        try:
            log.info("V3 open_app: %s on start screen; opening blank document via Ctrl+N", name)
            await press_key_in_window("ctrl+n", window=name)
            await asyncio.sleep(2.0)
            again = find_window(name)
            if again is not None and not self._is_office_start(app_kind, again[1]):
                return {"window": again[1], "hwnd": again[0]}
        except Exception as exc:
            log.warning("V3 open_app: Ctrl+N failed for %s: %s", name, exc)
        desc = (
            "плитка «Новый документ» на стартовом экране Word"
            if app_kind == "word"
            else "плитка «Пустая книга» (Blank workbook) на стартовом экране Excel"
        )
        provider = str(getattr(self._operator_config(), "provider", "deepseek") or "deepseek").casefold()
        log.info("V3 open_app: %s on start screen; opening blank document via vision", name)
        try:
            if provider in {"local", "hybrid"}:
                if self.vision is None:
                    raise OperatorVisionError("Локальное зрение недоступно в этой сборке.")
                await LocalVision(self.vision).click(desc, window=name, confirm=None)
            else:
                await self._get_cloud_vision().click(desc, window=name, double=True)
        except Exception as exc:
            log.warning("V3 open_app: start-screen tile click failed for %s: %s", name, exc)
        await asyncio.sleep(2.0)
        again = find_window(name)
        if again is not None and not self._is_office_start(app_kind, again[1]):
            return {"window": again[1], "hwnd": again[0]}
        # Fallback: the "Новый документ" tile is usually selected; Enter opens it.
        try:
            await press_key_in_window("enter", window=name)
            await asyncio.sleep(1.5)
            again = find_window(name)
            if again is not None and not self._is_office_start(app_kind, again[1]):
                return {"window": again[1], "hwnd": again[0]}
        except Exception as exc:
            log.warning("V3 open_app: Enter fallback failed for %s: %s", name, exc)
        log.warning("V3 open_app: новый документ %s не открылся (окно осталось «%s»)", name, title)
        return found

    async def _save_office_file(self, path: str, window: str = "") -> dict[str, Any]:
        """Save the active Word/Excel document via F12 + full path + Enter.

        The UI-driven Save As flow was fragile (tips, location lists, wrong
        button coordinates; alpha.36 test exhausted 12 steps without saving).
        F12 opens Save As; the filename field accepts a full path.
        """
        from .desktop_input import send_key_combo, send_unicode_text

        raw = str(path or "").strip().strip('"')
        if not raw:
            raise OperatorVisionError("Не указан путь для сохранения.")
        target = Path(raw).expanduser()
        if not target.is_absolute():
            target = _desktop_dir() / target
        # Word/Agent often writes C:\Users\PC\Desktop; on this PC the visible
        # shell Desktop is redirected to OneDrive\Desktop.  Resolve to the real
        # Desktop so the file is actually visible to the user.
        if target.parent == Path.home() / "Desktop":
            target = _desktop_dir() / target.name
        active = window or _active_window_title()
        low = (active or "").casefold()
        is_excel = any(key in low for key in ("excel", "эксель", "книга"))
        allowed_suffix = {".docx", ".doc", ".xlsx", ".xls", ".rtf", ".txt"}
        if target.suffix.casefold() not in allowed_suffix:
            target = target.with_suffix(".xlsx" if is_excel else ".docx")
        if target.exists():
            target = target.with_name(f"{target.stem}-{int(time.time())}{target.suffix}")
        target.parent.mkdir(parents=True, exist_ok=True)
        app = "Excel" if is_excel else "Word"
        log.info("V3 save_file: saving to %r via F12 in %s", str(target), app)
        await press_key_in_window("f12", window=app)
        await asyncio.sleep(1.8)
        await asyncio.to_thread(send_key_combo, "ctrl+a")
        await asyncio.sleep(0.2)
        await asyncio.to_thread(send_unicode_text, str(target))
        await asyncio.sleep(0.5)
        await asyncio.to_thread(send_key_combo, "enter")

        def _saved_ok() -> bool:
            try:
                return target.exists() and target.stat().st_size > 0
            except OSError:
                return False

        # Word may create the file a bit after Enter (real alpha.38 test:
        # file appeared 0.6 s after the old 2.5 s check → false failure).
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not _saved_ok():
            await asyncio.sleep(0.5)
        if not _saved_ok():
            await asyncio.to_thread(send_key_combo, "enter")
            deadline = time.monotonic() + 6.0
            while time.monotonic() < deadline and not _saved_ok():
                await asyncio.sleep(0.5)
        if not _saved_ok():
            raise OperatorVisionError(
                f"Файл не сохранился по пути {target} — проверьте диалог «Сохранить как»."
            )
        return {
            "path": str(target),
            "size": target.stat().st_size,
            "message": f"Сохранил документ: {target}.",
        }

    async def _discord_toggle_by_mouse(self, kind: str, state: str) -> dict[str, Any]:
        """Toggle Discord mic/deafen by clicking the icon (mouse), not a hotkey.

        DeepSeek vision was unreliable at reading the icon state: it returned
        empty JSON, and sometimes claimed a working mic was already muted (so
        we skipped the click) or claimed it was still on after a successful
        click (so the old code clicked a second time and undid the mute).
        State is now read from the actual pixels: Discord's muted icon has a
        red slash, the normal icon is grey.  Vision is used only to locate the
        icon coordinates.
        """
        from PIL import Image

        cv = CloudVision(self.deepseek, timeout=12.0)
        is_mic = kind == "mic"
        label = "микрофон" if is_mic else "наушники (deafen)"
        icon_desc = (
            "иконка микрофона (кнопка Mute/Unmute) в левом нижнем углу окна Discord"
            if is_mic
            else "иконка наушников (кнопка Deafen/Undeafen) в левом нижнем углу окна Discord"
        )
        want: bool | None = {"off": True, "on": False}.get(state)

        def icon_muted(shot_path: str | None, x: int, y: int) -> bool | None:
            """Detect a red slash in a small box around the icon."""
            if not shot_path:
                return None
            try:
                im = Image.open(shot_path).convert("RGB")
                box = (
                    max(0, x - 18),
                    max(0, y - 18),
                    min(im.width, x + 18),
                    min(im.height, y + 18),
                )
                crop = im.crop(box)
                total = 0
                red = 0
                for r, g, b in crop.getdata():
                    total += 1
                    if r > 110 and r > g + 35 and r > b + 35:
                        red += 1
                if total == 0:
                    return None
                return (red / total) >= 0.02
            except Exception as exc:
                log.warning("Discord icon pixel state failed: %s", exc)
                return None

        def icon_center(shot_path: str | None, x: int, y: int) -> tuple[int, int]:
            """Snap the VLM coordinate to the centroid of the actual icon pixels.

            Cloud vision locates the mic icon ~10 px left of its centre in real
            Discord screenshots (218 vs ~228); clicking that point lands on the
            edge and does nothing.  Find the red/grey icon cluster in a small
            box around the predicted point and use its centroid.
            """
            if not shot_path:
                return x, y
            try:
                im = Image.open(shot_path).convert("RGB")
                x0, y0 = max(0, x - 24), max(0, y - 18)
                x1, y1 = min(im.width, x + 25), min(im.height, y + 19)
                crop = im.crop((x0, y0, x1, y1))
                px = crop.load()
                sx = sy = n = 0
                for yy in range(crop.height):
                    for xx in range(crop.width):
                        r, g, b = px[xx, yy]
                        red = r > 110 and r > g + 35 and r > b + 35
                        bright = max(r, g, b) > 125 and (max(r, g, b) - min(r, g, b)) < 55
                        if red or bright:
                            sx += x0 + xx
                            sy += y0 + yy
                            n += 1
                if n >= 8:
                    # Real Discord test: VLM said (218,681), icon pixels centre
                    # (225,683) — the old click at 218 hit the icon's left edge.
                    return int(round(sx / n)), int(round(sy / n))
            except Exception as exc:
                log.warning("Discord icon centroid refinement failed: %s", exc)
            return x, y

        # Discord hides to tray when closed: reveal the existing window first
        # so the icon can be located, clicked and verified.
        try:
            await asyncio.to_thread(reveal_window, "Discord")
            await asyncio.sleep(0.8)
        except Exception as exc:
            log.debug("Discord reveal failed: %s", exc)
        located = None
        last_locate_error: Exception | None = None
        for attempt in range(3):
            try:
                located = await cv.locate(icon_desc, window="Discord")
                break
            except Exception as exc:
                last_locate_error = exc
                if attempt < 2:
                    # Discord may still be on its loading screen right after
                    # reveal_window; give it a moment and retry.
                    log.info("Discord icon locate attempt %d failed (%s); retrying", attempt + 1, exc)
                    await asyncio.sleep(2.5)
        if located is None:
            # Window still unavailable: the global hotkey via SendInput may
            # still toggle the mic, but we cannot verify it by pixels.
            hotkey = "ctrl+shift+m" if is_mic else "ctrl+shift+d"
            log.warning(
                "Discord window unavailable for icon check (%s); sending SendInput %s",
                last_locate_error, hotkey,
            )
            await asyncio.to_thread(send_key_combo, hotkey)
            await asyncio.sleep(1.0)
            return {
                "message": (
                    f"Discord: окно было скрыто; один раз отправил {hotkey} через SendInput — "
                    "проверьте иконку микрофона. Повторно не отправляю, чтобы не переключить обратно."
                ),
                "window": "Discord",
                "muted": None,
                "verification": "hotkey_only",
            }
        x = int(located["x"])
        y = int(located["y"])
        rx, ry = icon_center(located.get("shot"), x, y)
        log.info("Discord icon centroid refined (%s,%s) → (%s,%s)", x, y, rx, ry)
        x, y = rx, ry
        located = dict(located)
        located["x"], located["y"] = x, y
        before = icon_muted(located.get("shot"), x, y)
        log.info(
            "Discord icon located at (%s,%s) geometry left=%s top=%s %sx%s; red-pixel muted=%s",
            x, y, located.get("left"), located.get("top"), located.get("width"), located.get("height"), before,
        )
        if want is not None and before is want:
            return {
                "message": f"Discord: {label} уже {'выключен' if want else 'включён'} (по иконке).",
                "window": "Discord",
                "muted": before,
                "verification": "icon_pixels",
            }

        clicked = await cv.click_located(located)
        await asyncio.sleep(1.0)
        after = icon_muted(clicked.get("after_shot") or located.get("shot"), x, y)
        used_hotkey = False
        if want is not None and after is not None and after is not want:
            # The icon click missed (coordinates slightly off / click not
            # delivered).  Instead of clicking blind again, try Discord's own
            # global mute hotkey through SendInput (typing via SendInput works
            # in the real user session), then re-check the icon pixels.
            hotkey = "ctrl+shift+m" if is_mic else "ctrl+shift+d"
            log.info("Discord icon after click muted=%s, want=%s; trying SendInput %s", after, want, hotkey)
            try:
                await asyncio.to_thread(send_key_combo, hotkey)
                used_hotkey = True
                await asyncio.sleep(1.0)
                fresh = await asyncio.to_thread(capture_window, "Discord")
                after = icon_muted(str(fresh.path), x, y)
            except Exception as exc:
                log.warning("Discord hotkey fallback failed: %s", exc)
        if want is not None and after is not None and after is not want:
            raise OperatorVisionError(
                f"Не удалось {'выключить' if want else 'включить'} {label}: "
                f"после клика иконка остаётся {'перечёркнутой' if after else 'обычной'} — проверьте вручную."
            )
        if after is want and want is not None:
            how = "клик по иконке + SendInput" if used_hotkey else "клик по иконке"
            message = (
                f"Discord: {label} {'выключен' if want else 'включён'} — {how}, "
                "состояние проверено по иконке."
            )
        else:
            message = f"Discord: нажал иконку {label} мышью; состояние по иконке не подтверждено — проверьте."
        return {
            "message": message,
            "window": "Discord",
            "muted": after,
            "before_muted": before,
            "verification": "icon_pixels_after_click" if after is not None else "mouse_click",
            "hotkey_fallback": used_hotkey,
        }

    # ------------------------------------------------------------------ run
    async def run(
        self,
        goal: str,
        *,
        target: str = "",
        source: str = "voice_command",
        confirm: ConfirmCallback | None = None,
    ) -> OperatorResult:
        started = time.perf_counter()
        text = (goal or "").strip()
        self._goal = text
        op = self._operator_config()
        mode = str(getattr(op, "mode", "manage") or "manage")
        result = OperatorResult(success=False, message="")
        if not text:
            result.message = "Пустая задача для ИИ-оператора."
            return result
        instant = match_instant(text)
        if instant is not None and mode == "manage":
            instant_result = await self._run_instant(
                instant, target=target, confirm=confirm, mode=mode, source=source
            )
            if instant_result is not None:
                return instant_result
        from .skydive import is_chat_only_task, strip_agent_task, strip_base_task

        base_task = strip_base_task(text)
        if base_task is not None:
            if base_task:
                text = base_task
                self._goal = text
        else:
            agent_task = strip_agent_task(text)
            if agent_task is not None:
                return await self.run_agent(agent_task, target=target, source=source, confirm=confirm)
            if (
                bool(getattr(op, "agent_default", True))
                and mode in {"manage", "dry_run", "guide"}
                and not is_chat_only_task(text)
            ):
                return await self.run_agent(text, target=target, source=source, confirm=confirm)
        try:
            plan, planner, used_fallback = await self._plan_with_provider(text, target=target)
            result.planner = planner
            action = str(plan.get("action") or "")
            args = dict(plan.get("args") or {})
            if mode in {"dry_run", "guide"} and action not in {"clarify", "chat", "explain", "unsupported"}:
                try:
                    plan_text = action_description(action, args)
                except Exception:
                    plan_text = action
                prefix = "Пробный режим (dry-run)" if mode == "dry_run" else "Режим GUIDE (только показ)"
                result.success = True
                result.message = f"{prefix}: {plan_text}. Действие НЕ выполнено."
                result.action = action
                result.steps.append("dry_run:preview" if mode == "dry_run" else "guide:preview")
                result.details = {"planned_action": plan}
                return result
            # Safety/state correction: a bare "найди в поиске X" must leave
            # the results page open for a follow-up "открой третью ссылку".
            if action == "web_search_open_first":
                low = text.casefold().replace("ё", "е")
                wants_open = any(k in low for k in ("открой", "перейди", "нажми", "зайди", "открыть"))
                if not wants_open:
                    action = "browser_search"
                    plan["action"] = action
            result.action = action
            result.steps.append("plan:" + (action or "?"))
            if used_fallback:
                result.steps.insert(0, "fallback:deterministic")
            if action in {"clarify", "chat"}:
                answer = str(args.get("question") or args.get("answer") or "").strip()
                result.success = bool(answer)
                result.message = answer or "Не удалось сформировать уточнение."
                result.steps.append("reply")
                return result
            if action == "unsupported":
                reason = str(args.get("reason") or "Это действие пока не поддерживается ИИ-оператором V3.").strip()
                result.success = False
                result.message = reason
                result.steps.append("unsupported")
                return result
            if action == "sequence":
                steps = args.get("steps") or []
                if not isinstance(steps, list) or not steps:
                    result.success = False
                    result.message = "Планировщик вернул пустую последовательность шагов."
                    result.steps.append("sequence:empty")
                    return result
                max_steps = int(getattr(op, "max_steps", 6) or 6)
                messages: list[str] = []
                all_ok = True
                for index, step in enumerate(steps[:max_steps]):
                    step_action = str(step.get("action") or "")
                    step_args = dict(step.get("args") or {})
                    decision = evaluate_operator_action(
                        step_action,
                        mode=mode,
                        description=(
                            str(step_args.get("key") or "")
                            if step_action == "press_key"
                            else str(step_args.get("description") or "")
                        ),
                        window=str(step_args.get("window") or ""),
                    )
                    if not decision.allowed:
                        all_ok = False
                        messages.append(
                            f"Шаг {index + 1} запрещён: {decision.reason}"
                        )
                        result.steps.append("policy:deny")
                        break
                    if decision.needs_confirmation:
                        if confirm is None:
                            all_ok = False
                            messages.append(f"Шаг {index + 1}: требуется подтверждение, но оно недоступно.")
                            result.steps.append("policy:confirm-unavailable")
                            break
                        approved = await confirm(
                            "Подтвердите шаг ИИ-оператора",
                            f"Шаг {index + 1}/{len(steps)}: "
                            + action_description(step_action, step_args)
                            + "?",
                        )
                        if not approved:
                            all_ok = False
                            messages.append("Действие отменено пользователем.")
                            result.steps.append("policy:cancelled")
                            break
                        result.steps.append("policy:confirmed")
                    log.info(
                        "V3 operator sequence step %d/%d action=%s args=%s provider=%s",
                        index + 1, len(steps), step_action, step_args, planner,
                    )
                    try:
                        ok, msg, details, step_label = await self._execute(
                            step_action, step_args, confirm=confirm
                        )
                    except (BrowserError, ProfileError, OperatorVisionError) as exc:
                        all_ok = False
                        messages.append(
                            f"Шаг {index + 1} ({action_description(step_action, step_args)}): {exc}"
                        )
                        result.steps.append("sequence:failed")
                        break
                    result.steps.append(step_label)
                    result.details.setdefault("sequence", []).append(
                        {"action": step_action, "success": bool(ok), "message": msg}
                    )
                    messages.append(f"{index + 1}. {msg}")
                    if not ok:
                        all_ok = False
                        break
                result.success = all_ok
                result.message = "\n".join(messages) or (
                    "Последовательность выполнена." if all_ok else "Последовательность не выполнена."
                )
                return result

            decision: PolicyDecision = evaluate_operator_action(
                action,
                mode=mode,
                description=(
                    str(args.get("key") or "")
                    if action == "press_key"
                    else str(args.get("description") or "")
                ),
                window=str(args.get("window") or ""),
            )
            if not decision.allowed:
                if decision.recommendation_only:
                    result.success = True
                    result.message = (
                        "Рекомендация (режим «Только рекомендации»): "
                        + action_description(action, args)
                        + ". Действие не выполнялось."
                    )
                    result.steps.append("policy:recommend")
                else:
                    result.success = False
                    result.message = decision.reason or "Действие запрещено политикой безопасности."
                    result.steps.append("policy:deny")
                return result
            if decision.needs_confirmation:
                if confirm is None:
                    result.success = False
                    result.message = "Требуется подтверждение пользователя, но подтверждение недоступно."
                    result.steps.append("policy:confirm-unavailable")
                    return result
                approved = await confirm(
                    "Подтвердите действие ИИ-оператора",
                    action_description(action, args) + "?",
                )
                if not approved:
                    result.success = False
                    result.message = "Действие отменено пользователем."
                    result.steps.append("policy:cancelled")
                    return result
                result.steps.append("policy:confirmed")
            log.info("V3 operator action=%s args=%s provider=%s source=%s", action, args, planner, source)
            success, message, details, step = await self._execute(action, args, confirm=confirm)
            result.success = success
            result.message = message
            result.details = details
            result.steps.append(step)
            return result
        except PlanError as exc:
            result.success = False
            result.message = str(exc)
            result.steps.append("planner:error")
            return result
        except (BrowserError, ProfileError, OperatorVisionError) as exc:
            result.success = False
            result.message = str(exc)
            result.steps.append("skill:failed")
            return result
        except Exception as exc:
            log.exception("V3 operator failed")
            result.success = False
            result.message = f"Ошибка ИИ-оператора: {exc}"
            result.steps.append("error")
            return result
        finally:
            result.latency_ms = int((time.perf_counter() - started) * 1000)
            log.info(
                "V3 operator result: success=%s action=%s planner=%s latency_ms=%s message=%r",
                result.success, result.action, result.planner, result.latency_ms, result.message[:300],
            )

    async def _run_instant(
        self,
        instant: InstantCommand,
        *,
        target: str = "",
        confirm: ConfirmCallback | None = None,
        mode: str = "manage",
        source: str = "text",
    ) -> OperatorResult | None:
        """Execute a short deterministic command without calling a model."""
        import win32gui

        started = time.perf_counter()
        kind = instant.kind
        args = dict(instant.args)
        summary = instant.summary or kind

        def _result(ok: bool, message: str, action: str, details: dict[str, Any] | None = None) -> OperatorResult:
            latency_ms = int((time.perf_counter() - started) * 1000)
            log.info("V3 instant %s: ok=%s latency_ms=%s message=%r", action, ok, latency_ms, message[:200])
            return OperatorResult(
                success=ok,
                message=message,
                steps=[f"instant:{action}"],
                planner="v3:instant",
                action=action,
                details=dict(details or {}),
                latency_ms=latency_ms,
            )

        try:
            if kind == "scroll":
                from .desktop_input import cursor_pos, send_scroll

                delta = int(args.get("delta") or -6)
                window_title = ""
                found = None
                if target and "dekstor" not in target.casefold():
                    found = await asyncio.to_thread(find_window, target)
                if found is not None:
                    left, top, right, bottom = win32gui.GetWindowRect(found[0])
                    px, py = (left + right) // 2, (top + bottom) // 2
                    window_title = found[1]
                else:
                    px, py = await asyncio.to_thread(cursor_pos)
                    root = win32gui.WindowFromPoint((int(px), int(py)))
                    top_hwnd = win32gui.GetAncestor(root, 2) or root
                    under = str(win32gui.GetWindowText(top_hwnd) or "")
                    if "dekstor" in under.casefold():
                        log.info("V3 instant scroll skipped: pointer is over Dekstor")
                        return None
                    window_title = under
                await asyncio.to_thread(send_scroll, px, py, delta)
                await asyncio.sleep(0.35)
                direction = "вниз" if delta < 0 else "вверх"
                message = f"Прокрутил {direction} в окне «{window_title or 'под курсором'}» без ИИ-планировщика."
                return _result(True, message, "scroll", {"delta": delta, "window": window_title, "x": px, "y": py})

            if kind == "key":
                key = str(args.get("key") or "").strip()
                if not key:
                    return None
                window_title = target
                if not window_title or "dekstor" in window_title.casefold():
                    window_title = _active_window_title()
                if not window_title or "dekstor" in window_title.casefold():
                    return None
                decision = evaluate_operator_action("press_key", mode=mode, description=key, window=window_title)
                if not decision.allowed or decision.needs_confirmation:
                    log.info("V3 instant key %r skipped by policy (%s)", key, decision.reason)
                    return None
                found_key = await asyncio.to_thread(find_window, window_title)
                if found_key is None:
                    return None
                await press_key_in_window(key, window=found_key[1])
                await asyncio.sleep(0.35)
                return _result(True, f"{summary} — в окне «{found_key[1]}».", "press_key", {"key": key, "window": found_key[1]})

            if kind in {"open_app", "open_url", "browser_search", "steam_launch_game"}:
                action = {
                    "open_app": "open_app",
                    "open_url": "browser_open_url",
                    "browser_search": "browser_search",
                    "steam_launch_game": "steam_launch_game",
                }[kind]
                ok, message, details, _label = await self._execute(action, args, confirm=confirm)
                if not ok:
                    return None
                return _result(True, str(message), action, dict(details))

            if kind in {"youtube_next_video", "youtube_video_by_index"}:
                ok, message, details, _label = await self._execute(kind, args, confirm=confirm)
                if not ok:
                    return None
                return _result(True, str(message), kind, dict(details))

            if kind == "uia_click":
                from .uia import click_by_name

                name = str(args.get("name") or "").strip()
                window = str(args.get("window") or "").strip()
                if not name or not window:
                    return None
                decision = evaluate_operator_action(
                    "uia_click", mode=mode, description=f"{name} ({window})", window=window,
                )
                if not decision.allowed or decision.needs_confirmation:
                    # Forbidden/needs-confirmation goes through the Agent path;
                    # it will apply policy/confirmation there.
                    log.info("V3 instant uia_click %r/%r skipped by policy (%s)", name, window, decision.reason)
                    return None
                found = await asyncio.to_thread(click_by_name, name, window, "", 1)
                message = (
                    f"Нажал «{found.get('name')}» в окне «{found.get('window')}» "
                    "через UI Automation без ИИ-планировщика."
                )
                return _result(True, message, "uia_click", dict(found))
        except Exception as exc:
            log.info("V3 instant %s failed (%s); falling back to Agent", kind, exc)
            if kind in {"youtube_next_video", "youtube_video_by_index", "steam_launch_game"}:
                # Do not fall back to Agent here: it must not open another
                # Chrome window/tab, or blindly click Steam because the game
                # was not found in the installed library.
                return _result(False, str(exc), kind)
            return None
        return None

    async def run_agent(
        self,
        goal: str,
        *,
        target: str = "",
        source: str = "voice_command",
        confirm: ConfirmCallback | None = None,
    ) -> OperatorResult:
        """Skydive-style continuous see-plan-act loop (prefix 'агент/скайдайв')."""
        from .skydive import SkydiveAgent

        started = time.perf_counter()
        self._goal = goal
        op = self._operator_config()
        mode = str(getattr(op, "mode", "manage") or "manage")
        if mode == "recommend":
            return OperatorResult(
                success=False,
                message=(
                    "Режим «Только рекомендации»: Агент не выполняет действия. "
                    "Переключите режим на «Умное управление» или спросите совета без выполнения."
                ),
                steps=["agent:recommend_mode"],
                planner="v3:skydive",
                action="agent",
            )
        if mode not in {"manage", "dry_run", "guide"}:
            mode = "manage"
        provider = str(getattr(op, "provider", "deepseek") or "deepseek").casefold()
        if provider not in {"deepseek", "local", "hybrid"}:
            return OperatorResult(
                success=False,
                message=(
                    "Неизвестный провайдер для режима «Агент». Выберите DeepSeek, локальную модель или гибрид."
                ),
                steps=["agent:provider_unsupported"],
                planner="v3:skydive",
                action="agent",
            )
        llm = self.deepseek
        if provider == "local":
            if self.ollama is None:
                return OperatorResult(
                    success=False,
                    message="Локальная модель Ollama недоступна. Проверьте, что Ollama запущена и модель установлена.",
                    steps=["agent:provider_unavailable"],
                    planner="v3:skydive", action="agent",
                )
            from .local_model import OllamaSkydiveAdapter

            ai_cfg = getattr(self._config(), "ai", None)
            vision_model = str(
                getattr(ai_cfg, "ollama_vision_model", "")
                or getattr(ai_cfg, "ollama_model", "")
                or "gemma4:e2b"
            )
            llm = OllamaSkydiveAdapter(self.ollama, model=vision_model)
        if mode == "manage" and _wants_youtube_first_video(goal):
            try:
                ok, message, details, label = await self._execute("youtube_first_video", {}, confirm=confirm)
                if ok:
                    log.info("V3 direct browser follow-up: youtube_first_video → %s", details.get("url"))
                    return OperatorResult(
                        success=True,
                        message=message,
                        steps=[label],
                        planner="v3:deterministic",
                        action="youtube_first_video",
                        details=dict(details),
                    )
            except Exception as exc:
                log.info("V3 direct youtube_first_video unavailable (%s); using Agent", exc)
        index = _open_result_index(goal)
        if mode == "manage" and index and self._external_chrome_search:
            external_search = dict(self._external_chrome_search)
            try:
                desc = (
                    "первая органическая ссылка результата поиска (заголовок первого результата, не реклама)"
                    if index == 1
                    else f"ссылка результата поиска №{index} (органический результат под номером {index})"
                )
                clicked = await self._existing_chrome_click(
                    desc, str(external_search.get("window") or ""), int(external_search.get("hwnd") or 0)
                )
                if clicked.get("title") != external_search.get("window"):
                    self._external_chrome_search = None
                    message = (
                        f"Открыл результат №{index} в уже открытом окне Chrome: «{clicked.get('title')}»."
                    )
                    log.info("V3 direct browser follow-up (existing Chrome): result[%s] → %r", index, clicked.get("title"))
                    return OperatorResult(
                        success=True,
                        message=message,
                        steps=[f"browser.open_result_existing[{index}]"],
                        planner="v3:deterministic",
                        action="browser_open_result",
                        details=clicked,
                    )
            except Exception as exc:
                log.info("V3 existing-Chrome first-link click unavailable (%s); using Agent", exc)
        # Deterministic browser follow-ups: when the managed Chrome already
        # shows a Google/Yandex results page, «открой первую ссылку» must use
        # open_result(1) rather than a vision click on some other Chrome window
        # (real alpha.40 test: clicked/closed the wrong window, then failed).
        if mode == "manage" and self._browser is not None and not self._external_chrome_search:
            if index:
                try:
                    opened = await self._browser.open_result(index)
                    message = (
                        f"Открыл результат №{index}: «{opened.get('result_title') or opened.get('title')}» — "
                        f"{opened.get('url')}"
                    )
                    log.info("V3 direct browser follow-up: open_result[%s] → %s", index, opened.get("url"))
                    return OperatorResult(
                        success=True,
                        message=message,
                        steps=[f"browser.open_result_direct[{index}]"],
                        planner="v3:deterministic",
                        action="browser_open_result",
                        details=dict(opened),
                    )
                except Exception as exc:
                    log.info("V3 direct browser follow-up unavailable (%s); using Agent", exc)
        async def _tool_executor(name: str, args: dict[str, Any]) -> tuple[bool, str]:
            try:
                ok, message, _details, _label = await self._execute(name, dict(args), confirm=confirm)
                return bool(ok), str(message)
            except Exception as exc:
                log.warning("Agent tool %s failed: %s", name, exc)
                return False, f"Инструмент «{name}»: {exc}"

        max_seconds = int(getattr(op, "agent_max_seconds", 240) or 240)
        low_goal = goal.casefold()
        if any(word in low_goal for word in ("дождись", "загруз", "игра", "игру", "танк", "в бой")):
            # Games can take minutes on first launch; waiting must not be cut
            # short by the generic operator time budget.
            max_seconds = max(max_seconds, 420)
        from .decision import DecisionHelper

        try:
            helper_model = str(getattr(getattr(self._config(), "ai", None), "ollama_model", "") or "gemma4:e2b")
        except Exception:
            helper_model = "gemma4:e2b"
        decision_helper = DecisionHelper(
            self.ollama, model=helper_model,
            enabled=bool(getattr(op, "agent_local_helper", False)),
        )
        agent = SkydiveAgent(
            llm,
            max_steps=int(getattr(op, "agent_max_steps", 16) or 16),
            max_seconds=max_seconds,
            action_speed=str(getattr(op, "agent_action_speed", "balanced") or "balanced"),
            custom_instructions=str(getattr(op, "agent_custom_instructions", "") or ""),
            tool_executor=_tool_executor,
            dry_run=(mode == "dry_run"),
            guide_only=(mode == "guide"),
            private_capture=bool(getattr(op, "private_capture", False)),
            decision_helper=decision_helper,
            auto_finish_click=(provider == "local"),
        )
        data = await agent.run(goal, target=target, confirm=confirm)
        result = OperatorResult(
            success=bool(data.get("success")),
            message=str(data.get("message") or ""),
            steps=list(data.get("steps") or []),
            planner=str(data.get("planner") or "v3:skydive"),
            action="agent",
            details=dict(data.get("details") or {}),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        log.info(
            "V3 agent result: success=%s steps=%d latency_ms=%d message=%r",
            result.success, len(result.steps), result.latency_ms, result.message[:300],
        )
        return result

    def close_sync(self) -> None:
        """Stop the managed browser without waiting for an event loop.

        Called from the Qt shutdown path so the dedicated Chrome process cannot
        survive as an orphan holding a loopback DevTools port.
        """
        self._closed = True
        browser = self._browser
        self._browser = None
        if browser is not None:
            try:
                browser._terminate_process()
            except Exception:
                log.debug("V3 browser terminate failed", exc_info=True)

    async def close(self) -> None:
        self._closed = True
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                log.debug("V3 browser close failed", exc_info=True)
            self._browser = None
