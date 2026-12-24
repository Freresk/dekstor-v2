"""Generic Steam library lookup and game launch.

Do not hard-code CS2 (appid 730) or click the Steam UI blindly: read the real
Steam library (all library folders + appmanifest_*.acf) and launch the matched
installed game by appid through ``steam://rungameid/<appid>``.  This works for
any installed Steam game the user asks for.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_SKIP_APPIDS = {
    "228980",  # Steamworks Common Redistributables (runtime, not a game)
}

# Russian/English colloquial names.  Keys are after transliteration.
_GAME_ALIASES = {
    "ks": "counter strike 2",
    "ks2": "counter strike 2",
    "ks 2": "counter strike 2",
    "kontr straik 2": "counter strike 2",
    "kontr strayk 2": "counter strike 2",
    "kontrstrayk 2": "counter strike 2",
    "kontr straik": "counter strike 2",
    "kontr strayk": "counter strike 2",
    "kontrstraik 2": "counter strike 2",
    "counter strike": "counter strike 2",
    "counter strike 2": "counter strike 2",
    "cs 2": "counter strike 2",
    "cs2": "counter strike 2",
    "zomboid": "project zomboid",
    "zombi": "project zomboid",
    "zomboid project": "project zomboid",
    "proekt zomboid": "project zomboid",
    "project zomboid": "project zomboid",
    "obs": "obs studio",
    "obs studio": "obs studio",
    "oboi": "wallpaper engine",
    "wallpaper": "wallpaper engine",
    "wallpaper engine": "wallpaper engine",
    "engine wallpaper": "wallpaper engine",
}

_RU_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def _transliterate(value: str) -> str:
    return "".join(_RU_TRANSLIT.get(ch, ch) for ch in value.casefold())


def normalize_game_name(value: str) -> str:
    text = _transliterate(str(value or "").strip())
    text = re.sub(r"^(?:igra|igru|igry|igrat|game|the game)\s+", "", text).strip()
    text = re.sub(r"\s*&\s*", " and ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return _GAME_ALIASES.get(text, text)


def _vdf_unescape(value: str) -> str:
    # Only VDF's backslash/quote escapes.  Do NOT interpret "\\t" (or "\\n"):
    # a perfectly normal Windows path like "C:\\Tools" or "...\\test" would
    # otherwise be corrupted into a tab/newline.
    return str(value or "").replace("\\\\", "\\").replace('\\"', '"')


def _steam_root(custom: Path | str | None = None) -> Path | None:
    if custom:
        return Path(custom)
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            value, _kind = winreg.QueryValueEx(key, "SteamPath")
        if value:
            candidate = Path(str(value).strip('"'))
            if (candidate / "steamapps").is_dir() or (candidate / "Steam.exe").is_file():
                return candidate
    except Exception:
        pass
    for candidate in (
        Path(r"C:\Program Files (x86)\Steam"),
        Path(r"C:\Program Files\Steam"),
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Steam",
    ):
        try:
            if candidate.is_dir() and ((candidate / "steamapps").is_dir() or (candidate / "Steam.exe").is_file()):
                return candidate
        except Exception:
            continue
    return None


def _library_roots(steam_root: Path) -> list[Path]:
    roots: list[Path] = [steam_root]
    vdf = steam_root / "steamapps" / "libraryfolders.vdf"
    try:
        text = vdf.read_text(encoding="utf-8", errors="replace")
    except Exception:
        text = ""
    for match in re.finditer(r'"path"\s+"((?:[^"\\]|\\.)*)"', text, re.IGNORECASE):
        raw = _vdf_unescape(match.group(1))
        try:
            path = Path(raw)
            if path not in roots and path.is_dir():
                roots.append(path)
        except Exception:
            continue
    return roots


def _parse_manifest(path: Path) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None

    def field(name: str) -> str:
        m = re.search(rf'"{re.escape(name)}"\s+"((?:[^"\\]|\\.)*)"', text, re.IGNORECASE)
        return _vdf_unescape(m.group(1)).strip() if m else ""

    appid = field("appid") or ""
    name = field("name")
    if not appid.isdigit() or not name or appid in _SKIP_APPIDS:
        return None
    if "steamworks common redistributables" in name.casefold():
        return None
    install_dir = field("installdir")
    try:
        state_flags = int(field("StateFlags") or "0")
    except ValueError:
        state_flags = 0
    return {
        "appid": appid,
        "name": name,
        "installdir": install_dir,
        "state_flags": state_flags,
        "manifest": str(path),
    }


def list_installed_games(steam_root: Path | str | None = None) -> list[dict[str, Any]]:
    """Return installed Steam apps discovered from every configured library."""
    root = _steam_root(steam_root)
    if root is None:
        return []
    seen: dict[str, dict[str, Any]] = {}
    for library in _library_roots(root):
        steamapps = library / "steamapps"
        if not steamapps.is_dir():
            continue
        for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
            game = _parse_manifest(manifest)
            if game is None:
                continue
            # StateFlags bit 4 = fully installed; some Steam versions omit it
            # in freshly written manifests.  If the installdir is present,
            # accept it too.
            install_path = steamapps / "common" / str(game.get("installdir") or "")
            if not (game["state_flags"] & 4) and not install_path.is_dir():
                continue
            game["library"] = str(library)
            game["install_path"] = str(install_path) if install_path.is_dir() else ""
            seen.setdefault(game["appid"], game)
    return sorted(seen.values(), key=lambda item: item["name"].casefold())


def find_installed_game(
    query: str, games: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    """Fuzzy-match a requested title against installed Steam games."""
    wanted = normalize_game_name(query)
    if not wanted:
        return None
    if games is None:
        games = list_installed_games()
    if not games:
        return None
    wanted_tokens = set(wanted.split())
    best: tuple[float, dict[str, Any]] | None = None
    for game in games:
        name = normalize_game_name(str(game.get("name") or ""))
        if not name:
            continue
        if wanted == name:
            return game
        score = 0.0
        if len(wanted) >= 3 and (wanted in name or name in wanted):
            score = 0.94
        else:
            name_tokens = set(name.split())
            overlap = len(wanted_tokens & name_tokens) / max(1, len(wanted_tokens))
            ratio = SequenceMatcher(None, wanted, name).ratio()
            score = max(0.86 if wanted_tokens and wanted_tokens <= name_tokens else 0.0, overlap * 0.86, ratio * 0.9)
        if score >= 0.72 and (best is None or score > best[0]):
            best = (score, game)
    return best[1] if best is not None else None


def launch_steam_game(
    game: dict[str, Any], steam_root: Path | str | None = None
) -> dict[str, Any]:
    """Launch an installed game by appid via the Steam URL protocol."""
    appid = str(game.get("appid") or "").strip()
    if not appid.isdigit():
        raise ValueError("У игры Steam нет корректного AppID.")
    url = f"steam://rungameid/{appid}"
    started = time.time()
    method = "steam_url"
    try:
        # Launches through the registered Steam protocol handler; works even
        # when Steam is minimized or starting up and avoids Steam UI clicking.
        os.startfile(url)  # type: ignore[attr-defined]
    except Exception as exc:
        root = _steam_root(steam_root)
        exe = (root / "Steam.exe") if root is not None else None
        if exe is None or not exe.is_file():
            raise RuntimeError(f"Не удалось передать {url} в Steam: {exc}") from exc
        subprocess.Popen([str(exe), "-applaunch", appid], cwd=str(root))
        method = "steam_exe"
    log.info("Steam: launch requested appid=%s name=%r via %s", appid, game.get("name"), method)
    return {
        "appid": appid,
        "name": str(game.get("name") or ""),
        "url": url,
        "method": method,
        "started_at": started,
    }


def available_games_text(limit: int = 12) -> str:
    games = list_installed_games()
    if not games:
        return "установленные игры Steam не найдены"
    return ", ".join(str(g["name"]) for g in games[:limit])
