"""Desktop shortcut discovery/launch (read-only, no shell)."""

from __future__ import annotations

import logging
import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Common spoken Russian names -> words in shortcut titles.
_ALIASES = {
    "роблокс": "roblox",
    "роблок": "roblox",
    "roblox": "roblox",
    "стим": "steam",
    "стима": "steam",
    "steam": "steam",
    "дискорд": "discord",
    "дискорда": "discord",
    "discord": "discord",
    "хром": "chrome",
    "хрома": "chrome",
    "chrome": "chrome",
    "ютуб": "youtube",
    "ютуба": "youtube",
    "youtube": "youtube",
    "танки": "танков",
    "танков": "танков",
    "тель": "telegram",
    "телеграм": "telegram",
    "телеграма": "telegram",
    "telegram": "telegram",
    "обс": "obs",
    "стим": "steam",
    "вор": "gta",
    "гта": "gta",
    "майнкрафт": "minecraft",
    "майн": "minecraft",
    "кс": "counter",
    "кейси": "counter",
    "зумб": "zomboid",
    "зомбоид": "zomboid",
}

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def _normalize(value: str) -> str:
    text = (value or "").casefold().replace("ё", "е")
    text = re.sub(r"[^\w\s-]", " ", text)
    return " ".join(text.split())


def _translit(text: str) -> str:
    return "".join(_TRANSLIT.get(char, char) for char in text)


def _score(query: str, label: str) -> float:
    """Return a conservative similarity score for a shortcut label."""
    q = _normalize(query)
    stem = _normalize(Path(label).stem)
    if not q or not stem:
        return 0.0
    q_alias = _ALIASES.get(q, q)
    # Direct/alias containment in the shortcut title.
    if q in stem or stem in q:
        return 1.0
    if q_alias and (q_alias in stem or stem in q_alias):
        return 0.95
    q_lat = _translit(q_alias)
    stem_lat = _translit(stem)
    scores = [SequenceMatcher(None, q_lat, word).ratio() for word in stem_lat.split()]
    if stem_lat:
        scores.append(SequenceMatcher(None, q_lat, stem_lat).ratio())
    # "роблокс" -> "robloks" vs "roblox" is intentionally tolerant.
    return max(scores or [0.0])


class DesktopShortcutService:
    def __init__(self, directories: list[Path] | None = None) -> None:
        self._directories = directories

    def directories(self) -> list[Path]:
        if self._directories is not None:
            return list(self._directories)
        candidates: list[Path] = []
        home = Path.home()
        for base in (home / "Desktop", home / "OneDrive" / "Desktop", Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"):
            try:
                if base.is_dir() and base not in candidates:
                    candidates.append(base)
            except OSError:
                continue
        return candidates

    def shortcuts(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for directory in self.directories():
            try:
                entries = list(directory.iterdir())
            except OSError:
                continue
            for path in entries:
                if path.suffix.casefold() not in {".lnk", ".url"}:
                    continue
                name = path.stem
                key = name.casefold()
                if key in seen:
                    continue
                seen.add(key)
                result.append(
                    {
                        "name": name,
                        "path": str(path),
                        "suffix": path.suffix.casefold(),
                    }
                )
        result.sort(key=lambda item: item["name"].casefold())
        return result

    def find(self, query: str, minimum: float = 0.72) -> dict[str, Any] | None:
        query = (query or "").strip()
        if not query:
            return None
        best: dict[str, Any] | None = None
        best_score = 0.0
        for shortcut in self.shortcuts():
            score = _score(query, shortcut["name"])
            # Prefer the "Player" shortcut over Studio/tools on a tie.
            if score > best_score or (score == best_score and best is not None and "player" in shortcut["name"].casefold() and "studio" not in shortcut["name"].casefold()):
                best = shortcut
                best_score = score
        if best is not None and best_score >= minimum:
            return best
        return None

    def open(self, shortcut: dict[str, Any]) -> str:
        path = Path(str(shortcut["path"]))
        if path.suffix.casefold() not in {".lnk", ".url"} or not path.is_file():
            raise RuntimeError("Ярлык рабочего стола не найден.")
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError as exc:
            raise RuntimeError(f"Не удалось открыть ярлык «{shortcut['name']}»: {exc}") from exc
        return f"Открываю {shortcut['name']}."

    def names(self, limit: int = 25) -> list[str]:
        return [item["name"] for item in self.shortcuts()[:limit]]
