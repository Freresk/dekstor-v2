"""Open websites and site-specific search through the selected browser."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote_plus, urlparse

from ...core.models import SiteEntry

log = logging.getLogger(__name__)


class SiteError(RuntimeError):
    pass


class SiteService:
    def __init__(self, sites_repo, app_manager) -> None:
        self.sites_repo = sites_repo
        self.app_manager = app_manager

    def list(self) -> list[SiteEntry]:
        return self.sites_repo.list()

    def aliases(self) -> list[str]:
        values: list[str] = []
        for site in self.list():
            values.extend([site.name, *site.aliases])
        return list(dict.fromkeys(values))

    def find(self, name: str) -> SiteEntry | None:
        return self.sites_repo.find(name)

    @staticmethod
    def validate_url(url: str) -> str:
        url = (url or "").strip()
        if not url:
            raise SiteError("Пустой URL")
        # The action editor used to prefill "https://", so users could save
        # "https://https://youtube.com". Repair the doubled scheme.
        url = re.sub(r"^(https?://)(?:https?://)+", r"\1", url, flags=re.IGNORECASE)
        parsed = urlparse(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise SiteError("Ссылка должна начинаться с http:// или https://")
        if len(url) > 4096:
            raise SiteError("Слишком длинная ссылка")
        return url

    def open_url(self, url: str, browser: str | None = None) -> tuple[str, dict[str, Any]]:
        valid = self.validate_url(url)
        self.app_manager.open_url(valid, browser=browser)
        return f"Открываю {valid}", {"url": valid}

    def open_site(self, name: str, browser: str | None = None) -> tuple[str, dict[str, Any]]:
        site = self.find(name)
        if site is None:
            if re.match(r"^https?://", name, re.IGNORECASE):
                return self.open_url(name, browser=browser)
            raise SiteError(
                f"Сайт «{name}» не найден. Добавьте его в настройках → Интеграции → Сайты."
            )
        self.app_manager.open_url(site.url, browser=browser)
        return f"Открываю {site.name}.", {"url": site.url, "site": site.name}

    def search(self, site_name: str, query: str, browser: str | None = None) -> tuple[str, dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            raise SiteError("Пустой поисковый запрос")
        site = self.find(site_name) if site_name else None
        if site is None:
            site = self.find("Google")
        if site is None:
            raise SiteError("Поисковый сайт не настроен")
        template = site.search_url or f"https://www.google.com/search?q={{query}}"
        url = template.replace("{query}", quote_plus(query))
        self.app_manager.open_url(url, browser=browser)
        return f"Ищу «{query}» на {site.name}.", {"url": url, "site": site.name, "query": query}

    def upsert(self, site: SiteEntry) -> SiteEntry:
        site.url = self.validate_url(site.url)
        if site.search_url:
            template = site.search_url
            probe = template.replace("{query}", "test")
            self.validate_url(probe)
            site.search_url = template
        return self.sites_repo.upsert(site)
