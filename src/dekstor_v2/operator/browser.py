"""Managed-browser web skills for the V3 operator.

Uses a dedicated Chrome profile launched with a loopback-only DevTools port
and talks to it over the Chrome DevTools Protocol (CDP).  This is a separate
browser profile ("Dekstor V3"), so it never touches or restarts the user's own
Chrome window and does not need the insecure remote-debugging switch on it.

No Playwright dependency is required: websockets + httpx are already bundled.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx

log = logging.getLogger(__name__)


class BrowserError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def find_chrome() -> str:
    candidates = [
        os.environ.get("DEKSTOR_CHROME_PATH", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise BrowserError("Не найден Chrome/Edge для управляемого браузера.")


_RESULTS_JS = r"""
(() => {
  const out = [];
  const seen = new Set();
  const skipHosts = /(^|\.)(google\.[a-z.]+|googleadservices\.com|gstatic\.com|yandex\.[a-z.]+|yastatic\.net|yandexcloud\.net)$/i;
  const anchors = new Set();
  document.querySelectorAll('a[href]').forEach(a => anchors.add(a));
  for (const a of anchors) {
    let href = a.href || '';
    if (!href || !/^https?:/i.test(href)) continue;
    const h = a.querySelector('h2, h3');
    if (!h) continue;
    const title = (h.innerText || a.innerText || '').trim();
    if (!title || title.length < 2) continue;
    let u;
    try { u = new URL(href); } catch (e) { continue; }
    let isRedirect = false;
    if (u.hostname.includes('google.')) {
      if (u.pathname === '/url' && u.searchParams.get('q')) {
        href = u.searchParams.get('q');
        try { u = new URL(href); } catch (e) { continue; }
      } else if (u.pathname === '/goto' && u.searchParams.get('url')) {
        // Google's newer opaque /goto?url=... redirect links stay on
        // google.com until followed; keep them as the result target.
        isRedirect = true;
      } else {
        continue;
      }
    }
    if (u.hostname.includes('yandex.')) {
      const q = u.searchParams.get('url') || u.searchParams.get('text');
      if (q && /^https?:/i.test(q)) { href = q; try { u = new URL(href); } catch (e) { continue; } }
      else if (u.pathname.includes('clck')) { isRedirect = true; }
      else continue;
    }
    if (!isRedirect && skipHosts.test(u.hostname)) continue;
    if (a.closest('[data-text-ad], [data-hveid] [aria-label*="Реклама"], [aria-label*="Реклама"]')) continue;
    if (/(^|[?&])(adurl|gclid)=/.test(href)) continue;
    if (seen.has(href)) continue;
    seen.add(href);
    out.push({title, href});
  }
  return out;
})()
"""

_FIRST_VIDEO_JS = r"""
(() => {
  const selectors = [
    'a#video-title-link[href*="/watch"]',
    'a#video-title[href*="/watch"]',
    'ytd-rich-grid-media a[href*="/watch"]',
    'ytd-rich-item-renderer a[href*="/watch"]',
    'a[href*="/watch"]'
  ];
  const seen = new Set();
  for (const sel of selectors) {
    for (const a of document.querySelectorAll(sel)) {
      const href = a.href || '';
      if (!href.includes('/watch')) continue;
      if (seen.has(href)) continue;
      seen.add(href);
      const title = (a.getAttribute('title') || a.innerText || a.getAttribute('aria-label') || '').trim();
      if (!title) continue;
      // Skip navigation/header links, Shorts and known non-video links.
      const rect = a.getBoundingClientRect();
      if (rect.width < 80 || rect.height < 40) continue;
      return {title, href};
    }
  }
  return null;
})()
"""

_CONSENT_JS = r"""
(() => {
  const wanted = ['принять все', 'accept all', 'я согласен', 'согласен', 'alle akzeptieren', 'tout accepter'];
  const nodes = [...document.querySelectorAll('button, input[type="submit"], [role="button"]')];
  for (const b of nodes) {
    const t = ((b.innerText || b.value || b.getAttribute('aria-label') || '') + '').toLowerCase().trim();
    if (wanted.some(w => t === w || t.includes(w))) {
      b.click();
      return t;
    }
  }
  return '';
})()
"""


class BrowserController:
    """One managed Chrome window + CDP page session."""

    def __init__(self, profile_dir: Path, *, chrome_path: str | None = None, engine: str = "google"):
        self.profile_dir = Path(profile_dir).expanduser().resolve()
        self.chrome_path = chrome_path or find_chrome()
        self.engine = engine
        self._port: int | None = None
        self._proc: subprocess.Popen | None = None
        self._ws = None
        self._recv_task: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._cmd_lock = asyncio.Lock()
        self._start_lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._ws is not None and self._recv_task is not None and not self._recv_task.done()

    async def ensure_started(self) -> None:
        if self.running:
            return
        async with self._start_lock:
            if self.running:
                return
            await self._launch()

    async def _launch(self) -> None:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        port = _free_port()
        self._port = port
        base = f"http://127.0.0.1:{port}"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        # On some machines Chrome refuses to start inside a custom profile
        # without disabling its sandbox (exit code 0x80000003 when launched from
        # an automated process).  Try the secure variant first, then fall back
        # for this dedicated, loopback-only test browser profile.
        attempts: list[tuple[list[str], float]] = [([], 8.0), (["--no-sandbox", "--disable-gpu"], 15.0)]
        version: dict[str, Any] = {}
        for extra, wait_seconds in attempts:
            args = [
                self.chrome_path,
                f"--remote-debugging-port={port}",
                "--remote-debugging-address=127.0.0.1",
                "--remote-allow-origins=*",
                f"--user-data-dir={self.profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-sync",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-features=Translate,OptimizationHints,MediaRouter",
                "--test-type",
                "--window-size=1280,940",
                "--window-position=320,65",
                *extra,
                "--new-window",
                "about:blank",
            ]
            try:
                self._proc = subprocess.Popen(
                    args,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
            except OSError as exc:
                raise BrowserError(f"Не удалось запустить управляемый браузер: {exc}") from exc
            deadline = time.time() + wait_seconds
            async with httpx.AsyncClient(timeout=2.0) as client:
                while time.time() < deadline:
                    if self._proc.poll() is not None:
                        break
                    try:
                        response = await client.get(base + "/json/version")
                        if response.status_code == 200:
                            version = response.json()
                            break
                    except Exception:
                        pass
                    await asyncio.sleep(0.3)
            if version:
                break
            self._terminate_process()
            log.warning("Controlled Chrome attempt failed (extra=%s); retrying", extra)
        if not version:
            raise BrowserError("Управляемый Chrome не открыл DevTools-порт (таймаут).")
        ws_url = ""
        # A page target from the initial about:blank window.
        async with httpx.AsyncClient(timeout=5.0) as client:
            for _ in range(20):
                try:
                    targets = (await client.get(base + "/json/list")).json()
                except Exception:
                    targets = []
                pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
                await asyncio.sleep(0.25)
        if not ws_url:
            self._terminate_process()
            raise BrowserError("Управляемый Chrome не создал вкладку.")
        try:
            from websockets.asyncio.client import connect

            self._ws = await connect(ws_url, max_size=16 * 1024 * 1024, open_timeout=10)
        except Exception as exc:
            self._terminate_process()
            raise BrowserError(f"Не удалось подключиться к Chrome по CDP: {exc}") from exc
        self._recv_task = asyncio.create_task(self._recv_loop())
        await self._cmd("Page.enable")
        await self._cmd("Runtime.enable")
        await self._bring_to_front()
        log.info("V3 browser launched: profile=%s port=%s", self.profile_dir, port)

    def _terminate_process(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def _recv_loop(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    message = json.loads(raw)
                except Exception:
                    continue
                message_id = message.get("id")
                if message_id is None:
                    continue
                future = self._pending.pop(int(message_id), None)
                if future is None or future.done():
                    continue
                if "error" in message:
                    future.set_exception(BrowserError(str(message["error"])))
                else:
                    future.set_result(message.get("result") or {})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("CDP receive loop ended: %s", exc)
        finally:
            pending = list(self._pending.values())
            self._pending.clear()
            for future in pending:
                if not future.done():
                    future.set_exception(BrowserError("CDP-соединение закрыто."))

    async def _cmd(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._ws is None:
            raise BrowserError("Браузер не запущен.")
        async with self._cmd_lock:
            self._next_id += 1
            message_id = self._next_id
            future: asyncio.Future = asyncio.get_running_loop().create_future()
            self._pending[message_id] = future
            try:
                await self._ws.send(json.dumps({"id": message_id, "method": method, "params": params or {}}))
                return await asyncio.wait_for(future, timeout=20)
            except asyncio.TimeoutError as exc:
                self._pending.pop(message_id, None)
                raise BrowserError(f"Chrome не ответил на {method} (таймаут).") from exc

    async def evaluate(self, expression: str) -> Any:
        result = await self._cmd(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
                "userGesture": True,
            },
        )
        if result.get("exceptionDetails"):
            details = result["exceptionDetails"]
            raise BrowserError(f"Ошибка JS: {details.get('text') or details}")
        remote = result.get("result") or {}
        return remote.get("value")

    async def wait_ready(self, timeout: float = 15.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                state = await self.evaluate("document.readyState")
                href = await self.evaluate("location.href")
                if state in {"interactive", "complete"} and href and href != "about:blank":
                    await asyncio.sleep(0.5)
                    return
            except BrowserError:
                pass
            await asyncio.sleep(0.3)

    async def navigate(self, url: str, *, timeout: float = 15.0) -> None:
        await self.ensure_started()
        await self._cmd("Page.navigate", {"url": url})
        await self.wait_ready(timeout)
        await self._handle_consent()
        await self._bring_to_front()

    async def _bring_to_front(self) -> None:
        """Raise the managed Chrome window above the user's own Chrome.

        Real alpha.40 test: the managed results page was open on the left, but
        the user's full-screen YouTube window was in front.  The Agent's
        screenshot showed YouTube and vision_click clicked the wrong window.
        """
        try:
            await self._cmd("Page.bringToFront")
            await asyncio.sleep(0.25)
        except Exception:
            log.debug("Page.bringToFront failed", exc_info=True)

    async def _handle_consent(self) -> None:
        try:
            clicked = await self.evaluate(_CONSENT_JS)
            if clicked:
                log.info("V3 browser: consent clicked (%s)", clicked)
                await asyncio.sleep(1.0)
        except Exception:
            pass

    async def _page_info(self) -> dict[str, Any]:
        try:
            value = await self.evaluate(
                "({href: location.href, title: document.title, host: location.hostname})"
            )
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    async def search(self, query: str, engine: str = "") -> dict[str, Any]:
        """Run a search and leave the managed browser on the results page."""
        query = (query or "").strip()
        if not query:
            raise BrowserError("Пустой поисковый запрос.")
        engine = (engine or self.engine or "google").casefold()
        await self.ensure_started()
        if engine.startswith("yandex"):
            url = "https://yandex.ru/search/?text=" + quote_plus(query)
        else:
            url = "https://www.google.com/search?q=" + quote_plus(query) + "&hl=ru&num=10"
        await self.navigate(url, timeout=20.0)
        await asyncio.sleep(0.4)
        info = await self._page_info()
        body = ""
        try:
            body = str(await self.evaluate("(document.body && document.body.innerText || '').slice(0, 1200)"))
        except Exception:
            body = ""
        low = (str(info.get("title") or "") + " " + body).casefold()
        if any(word in low for word in ("captcha", "подтвердите, что вы не робот", "are you a robot", "verify you are human", "не робот")):
            raise BrowserError(
                "Поисковик показал капчу. Откройте управляемый браузер, пройдите проверку и повторите команду."
            )
        results = await self.evaluate(_RESULTS_JS)
        if not isinstance(results, list):
            results = []
        cleaned = [item for item in results if isinstance(item, dict) and item.get("href")]
        return {
            "query": query,
            "engine": engine,
            "url": str(info.get("href") or ""),
            "title": str(info.get("title") or ""),
            "results": cleaned,
            "results_count": len(cleaned),
        }

    async def _click_result_and_verify(self, first: dict[str, Any], *, index: int, query: str, engine: str) -> dict[str, Any]:
        await self.navigate(str(first["href"]), timeout=20.0)
        await asyncio.sleep(0.4)
        final = await self._page_info()
        final_href = str(final.get("href") or "")
        try:
            final_host = urlparse(final_href).hostname or ""
        except Exception:
            final_host = ""
        search_host = "yandex" if engine.startswith("yandex") else "google"
        if not final_href or search_host in final_host.casefold():
            raise BrowserError(
                f"Не удалось открыть результат «{first.get('title')}»: остались на {final_href or 'пустой странице'}."
            )
        title = str(final.get("title") or first.get("title") or "").strip()
        return {
            "query": query,
            "result_index": index,
            "result_title": str(first.get("title") or ""),
            "url": final_href,
            "title": title,
        }

    async def search_open_first(self, query: str, engine: str = "") -> dict[str, Any]:
        """Search the web and open the first organic result (DOM-based)."""
        found = await self.search(query, engine)
        results = found.get("results") or []
        if not results:
            raise BrowserError(
                f"Не удалось прочитать результаты поиска ({found.get('title') or 'нет заголовка'})."
            )
        first = results[0]
        opened = await self._click_result_and_verify(
            first, index=1, query=str(found.get("query") or query), engine=str(found.get("engine") or engine or "google")
        )
        opened["results_count"] = len(results)
        return opened

    async def open_result(self, index: int, engine: str = "") -> dict[str, Any]:
        """Open the Nth organic result of the current managed-browser page."""
        try:
            index = int(index)
        except Exception as exc:
            raise BrowserError("Номер результата должен быть числом.") from exc
        if index < 1:
            raise BrowserError("Номер результата должен быть не меньше 1.")
        await self.ensure_started()
        info = await self._page_info()
        results = await self.evaluate(_RESULTS_JS)
        if not isinstance(results, list):
            results = []
        results = [item for item in results if isinstance(item, dict) and item.get("href")]
        if not results:
            raise BrowserError(
                "На текущей странице не найдены результаты поиска. Сначала выполните поиск в управляемом браузере."
            )
        if index > len(results):
            raise BrowserError(
                f"В выдаче только {len(results)} результат(ов), а запрошен {index}-й."
            )
        chosen = results[index - 1]
        host = str(info.get("host") or "").casefold()
        detected_engine = "yandex" if "yandex" in host else ("google" if "google" in host else (engine or self.engine))
        return await self._click_result_and_verify(
            chosen,
            index=index,
            query="",
            engine=detected_engine,
        )

    async def youtube_first_video(self) -> dict[str, Any]:
        await self.ensure_started()
        await self.navigate("https://www.youtube.com/", timeout=20.0)
        await asyncio.sleep(1.0)
        await self._handle_consent()
        for _ in range(8):
            try:
                found = await self.evaluate(_FIRST_VIDEO_JS)
            except Exception:
                found = None
            if isinstance(found, dict) and found.get("href"):
                break
            await asyncio.sleep(0.7)
        else:
            found = None
        if not isinstance(found, dict) or not found.get("href"):
            # A fresh managed profile has no watch history, so YouTube's home
            # is often an empty "Попробуйте найти что-нибудь" state (real
            # alpha.40 test).  Fall back to Trending, then to search results:
            # both contain ordinary videos that _FIRST_VIDEO_JS can read.
            for fallback_url in (
                "https://www.youtube.com/feed/trending",
                "https://www.youtube.com/results?search_query=%D0%BD%D0%BE%D0%B2%D0%BE%D1%81%D1%82%D0%B8",
            ):
                log.info("YouTube home has no videos; fallback to %s", fallback_url)
                await self.navigate(fallback_url, timeout=20.0)
                await asyncio.sleep(1.2)
                await self._handle_consent()
                for _ in range(10):
                    try:
                        found = await self.evaluate(_FIRST_VIDEO_JS)
                    except Exception:
                        found = None
                    if isinstance(found, dict) and found.get("href"):
                        break
                    await asyncio.sleep(0.7)
                if isinstance(found, dict) and found.get("href"):
                    break
                found = None
        if not isinstance(found, dict) or not found.get("href"):
            info = await self._page_info()
            raise BrowserError(
                f"На главной YouTube не найдено первое видео (страница: {info.get('title') or '?'})."
            )
        await self.navigate(str(found["href"]), timeout=20.0)
        await asyncio.sleep(1.0)
        final = await self._page_info()
        if "/watch" not in str(final.get("href") or ""):
            raise BrowserError(
                f"После клика открылась не страница видео: {final.get('href') or '?'}."
            )
        return {
            "url": str(final.get("href") or ""),
            "title": str(final.get("title") or found.get("title") or "").strip(),
            "video_title": str(found.get("title") or "").strip(),
        }

    async def youtube_next_video(self) -> dict[str, Any]:
        await self.ensure_started()
        before = await self._page_info()
        if "/watch" not in str(before.get("href") or ""):
            raise BrowserError("YouTube: сначала откройте видео, затем просите следующее.")
        clicked = await self.evaluate(
            "(() => { const b=document.querySelector('.ytp-next-button'); if(!b) return false; b.click(); return true; })()"
        )
        if not clicked:
            raise BrowserError("Кнопка «Следующее видео» не найдена в плеере.")
        for _ in range(20):
            await asyncio.sleep(0.4)
            after = await self._page_info()
            if str(after.get("href") or "") != str(before.get("href") or "") and "/watch" in str(after.get("href") or ""):
                return {
                    "url": str(after.get("href") or ""),
                    "title": str(after.get("title") or "").strip(),
                    "previous_url": str(before.get("href") or ""),
                }
        raise BrowserError("После нажатия «Следующее видео» страница не сменилась.")

    async def close(self) -> None:
        try:
            if self._recv_task is not None:
                self._recv_task.cancel()
                try:
                    await self._recv_task
                except (asyncio.CancelledError, Exception):
                    pass
            if self._ws is not None:
                try:
                    await self._ws.close()
                except Exception:
                    pass
        finally:
            self._ws = None
            self._recv_task = None
            self._pending.clear()
            self._terminate_process()
