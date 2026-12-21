"""Small, bounded local file search for the command channel."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_TEXT_SUFFIXES = {
    ".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".html",
    ".css", ".xml", ".yml", ".yaml", ".ini", ".cfg", ".sql", ".toml", ".docx",
}
_SKIP_DIRS = {"__pycache__", "node_modules", ".git", ".venv", "venv", "AppData"}


class FileSearchService:
    def roots(self) -> list[Path]:
        home = Path.home()
        candidates = [
            home / "Desktop",
            home / "Documents",
            home / "Downloads",
            home / "OneDrive" / "Desktop",
            home / "OneDrive" / "Documents",
        ]
        for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            value = os.environ.get(env, "").strip()
            if value:
                candidates.append(Path(value))
        result: list[Path] = []
        for item in candidates:
            try:
                if item.is_dir() and item not in result:
                    result.append(item)
            except OSError:
                continue
        return result or [home]

    def search_name(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        needle = query.strip().casefold()
        if not needle:
            return []
        found: list[dict[str, Any]] = []
        scanned = 0
        for root in self.roots():
            for directory, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
                if len(Path(directory).parts) - len(root.parts) > 6:
                    dirs[:] = []
                    continue
                for name in files:
                    scanned += 1
                    if scanned > 20000 or len(found) >= limit:
                        return found
                    if needle in name.casefold():
                        path = Path(directory) / name
                        try:
                            found.append({"path": str(path), "name": name, "size": path.stat().st_size})
                        except OSError:
                            continue
        return found

    def search_content(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        needle = query.strip().casefold()
        if not needle:
            return []
        found: list[dict[str, Any]] = []
        scanned = 0
        for root in self.roots():
            for directory, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
                if len(Path(directory).parts) - len(root.parts) > 5:
                    dirs[:] = []
                    continue
                for name in files:
                    path = Path(directory) / name
                    if path.suffix.casefold() not in _TEXT_SUFFIXES:
                        continue
                    scanned += 1
                    if scanned > 4000 or len(found) >= limit:
                        return found
                    try:
                        if path.stat().st_size > 2 * 1024 * 1024:
                            continue
                        raw = path.read_bytes()
                        if b"\x00" in raw[:2048]:
                            continue
                        text = raw.decode("utf-8", errors="ignore")
                        if needle in text.casefold():
                            line = next(
                                (row.strip() for row in text.splitlines() if needle in row.casefold()),
                                "",
                            )
                            found.append(
                                {
                                    "path": str(path),
                                    "name": name,
                                    "size": path.stat().st_size,
                                    "line": line[:300],
                                }
                            )
                    except (OSError, UnicodeError):
                        continue
        return found

    def run(self, mode: str, query: str) -> tuple[str, dict[str, Any]]:
        query = query.strip().strip("«»\"'")
        if not query:
            return "Пустой запрос поиска файлов.", {"results": []}
        results = self.search_content(query) if mode == "content" else self.search_name(query)
        if not results:
            return f"Файлы по запросу «{query}» не найдены.", {"results": [], "query": query}
        lines = []
        for item in results:
            suffix = f" — {item['line']}" if item.get("line") else ""
            lines.append(f"• {item['path']}{suffix}")
        return f"Найдено файлов: {len(results)}.\n" + "\n".join(lines), {
            "results": results,
            "query": query,
            "mode": mode,
        }
