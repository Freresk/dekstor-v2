"""RSS/Atom news reader.  No account is required."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": "DekstorV2/2.5 (+https://github.com/Freresk/dekstor-v2)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
}


class NewsError(RuntimeError):
    pass


def _published(entry: Any) -> float:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                return float(time.mktime(value))
            except (TypeError, ValueError, OverflowError):
                continue
    return 0.0


def fetch_news(feeds: list[str], limit: int = 5) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch a bounded set of latest headlines from the user's RSS feeds."""
    import feedparser

    cleaned = [str(feed).strip() for feed in feeds if str(feed).strip()]
    if not cleaned:
        return [], []
    entries: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    with httpx.Client(timeout=8.0, follow_redirects=True, headers=_HEADERS) as client:
        for feed_url in cleaned[:12]:
            try:
                response = client.get(feed_url)
                response.raise_for_status()
                parsed = feedparser.parse(response.content)
                source = str(parsed.feed.get("title") or feed_url)
                for entry in parsed.entries[: max(1, limit * 3)]:
                    title = str(entry.get("title") or "").strip()
                    link = str(entry.get("link") or "").strip()
                    if not title:
                        continue
                    key = link or title
                    if key in seen:
                        continue
                    seen.add(key)
                    entries.append(
                        {
                            "title": " ".join(title.split()),
                            "link": link,
                            "source": " ".join(source.split()),
                            "published": _published(entry),
                        }
                    )
            except Exception as exc:
                log.warning("RSS feed failed (%s): %s", feed_url[:100], exc)
                errors.append(f"RSS {feed_url}: {exc}")
    entries.sort(key=lambda item: item["published"], reverse=True)
    return entries[: max(1, limit)], errors
