"""GitHub Releases update check (architecture only; no silent install)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

from .. import __version__
from ..constants import GITHUB_RELEASES_URL

log = logging.getLogger(__name__)


@dataclass(slots=True)
class UpdateInfo:
    current: str
    latest: str
    available: bool
    url: str
    notes: str = ""
    error: str = ""

    @property
    def message(self) -> str:
        if self.error:
            return self.error
        if self.available:
            return f"Доступна новая версия {self.latest} (у вас {self.current})."
        return f"У вас последняя версия {self.current}."


def _version_tuple(value: str) -> tuple[int, ...]:
    cleaned = value.strip().lstrip("vV")
    parts = re.split(r"[.+-]", cleaned)
    numbers: list[int] = []
    for part in parts:
        match = re.match(r"(\d+)", part)
        if not match:
            break
        numbers.append(int(match.group(1)))
    return tuple(numbers or [0])


class UpdateService:
    def __init__(self, releases_url: str = GITHUB_RELEASES_URL) -> None:
        self.releases_url = releases_url
        match = re.search(r"github\.com/([^/]+)/([^/]+)", releases_url)
        self.owner = match.group(1) if match else ""
        self.repo = match.group(2).rstrip("/") if match else ""
        if self.repo.endswith(".git"):
            self.repo = self.repo[:-4]

    async def check(self, current: str = __version__) -> UpdateInfo:
        if not self.owner or not self.repo:
            return UpdateInfo(current, current, False, self.releases_url, error="Репозиторий обновлений не настроен.")
        api = f"https://api.github.com/repos/{self.owner}/{self.repo}/releases/latest"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    api,
                    headers={"Accept": "application/vnd.github+json", "User-Agent": "DekstorV2"},
                )
                if response.status_code == 404:
                    return UpdateInfo(
                        current,
                        current,
                        False,
                        self.releases_url,
                        error="Релизы на GitHub пока не опубликованы.",
                    )
                if response.status_code != 200:
                    return UpdateInfo(
                        current,
                        current,
                        False,
                        self.releases_url,
                        error=f"GitHub вернул HTTP {response.status_code}.",
                    )
                data = response.json()
        except httpx.HTTPError as exc:
            return UpdateInfo(current, current, False, self.releases_url, error=f"Нет связи с GitHub: {exc}")
        latest = str(data.get("tag_name") or data.get("name") or current)
        url = str(data.get("html_url") or self.releases_url)
        notes = str(data.get("body") or "")[:2000]
        available = _version_tuple(latest) > _version_tuple(current)
        return UpdateInfo(current, latest, available, url, notes)
