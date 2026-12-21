"""Steam Web API connector: recent games and game news only."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

log = logging.getLogger(__name__)

API_BASE = "https://api.steampowered.com"


class SteamError(RuntimeError):
    pass


def normalize_steam_id(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if value.isdigit():
        return value
    # Accept a profile URL; the vanity name is resolved later via API.
    match = re.search(r"steamcommunity\.com/(?:id|profiles)/([^/?#]+)", value)
    if match:
        return match.group(1)
    return value


def _get(client: httpx.Client, path: str, params: dict[str, Any]) -> dict[str, Any]:
    response = client.get(f"{API_BASE}/{path}", params=params, timeout=12.0)
    if response.status_code in {401, 403}:
        raise SteamError("Steam отклонил API-ключ. Проверьте ключ и профиль Steam.")
    response.raise_for_status()
    data = response.json()
    return data.get("response", data)


def resolve_steam_id(api_key: str, steam_id: str) -> str:
    steam_id = normalize_steam_id(steam_id)
    if not steam_id:
        raise SteamError("Не указан SteamID или ссылка на профиль.")
    if steam_id.isdigit():
        return steam_id
    with httpx.Client() as client:
        data = _get(
            client,
            "ISteamUser/ResolveVanityURL/v1/",
            {"key": api_key, "vanityurl": steam_id},
        )
    if data.get("success") != 1 or not data.get("steamid"):
        raise SteamError("Steam-профиль с таким именем не найден.")
    return str(data["steamid"])


def fetch_steam(api_key: str, steam_id: str, limit: int = 3) -> dict[str, Any]:
    if not api_key:
        raise SteamError("Steam Web API key не задан.")
    resolved = resolve_steam_id(api_key, steam_id)
    with httpx.Client() as client:
        recent = _get(
            client,
            "IPlayerService/GetRecentlyPlayedGames/v1/",
            {"key": api_key, "steamid": resolved, "count": max(1, min(10, limit))},
        )
        recent_games = recent.get("games") or []
        games = recent_games
        source = "recent"
        if not games:
            # Many public profiles hide "recent activity" while the library
            # itself is still readable. Show the most played owned games
            # instead of claiming that Steam returned nothing.
            owned = _get(
                client,
                "IPlayerService/GetOwnedGames/v1/",
                {
                    "key": api_key,
                    "steamid": resolved,
                    "include_appinfo": 1,
                    "include_played_free_games": 1,
                },
            )
            library = owned.get("games") or []
            library.sort(key=lambda item: int(item.get("playtime_forever") or 0), reverse=True)
            games = library[: max(1, limit)]
            source = "owned"
        text_lines: list[str] = []
        for game in games[:limit]:
            name = str(game.get("name") or "Игра")
            if source == "owned":
                hours = round(float(game.get("playtime_forever") or 0) / 60, 1)
                suffix = f" — {hours} ч всего" if hours else ""
            else:
                hours = round(float(game.get("playtime_2weeks") or 0) / 60, 1)
                suffix = f" — {hours} ч за 2 недели" if hours else ""
            text_lines.append(f"{name}{suffix}")
        news_lines: list[str] = []
        for game in games[:2]:
            appid = game.get("appid")
            game_name = str(game.get("name") or "")
            if not appid:
                continue
            try:
                news = _get(
                    client,
                    "ISteamNews/GetNewsForApp/v2/",
                    {"appid": appid, "count": 1, "maxlength": 240},
                )
                items = news.get("newsitems") or []
                if items:
                    title = " ".join(str(items[0].get("title") or "").split())
                    if title:
                        news_lines.append(f"{game_name}: {title}")
            except Exception as exc:
                log.debug("Steam news failed for %s: %s", appid, exc)
    return {
        "steam_id": resolved,
        "games": text_lines,
        "news": news_lines,
        "has_games": bool(text_lines),
        "source": source,
        "recent_hidden": source == "owned" and not recent_games,
    }


def _format_price(value: Any, currency: str) -> str:
    try:
        amount = float(value) / 100.0
    except (TypeError, ValueError):
        return ""
    text = f"{amount:,.2f}".replace(",", " ").replace(".", ",")
    if text.endswith(",00"):
        text = text[:-3]
    return f"{text} {'₽' if currency.upper() == 'RUB' else currency}"


def _search_price(value: str) -> str:
    """Convert Steam's localized '2 339 руб' / '233,40 руб' price to rubles."""
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    match = re.search(r"[\d\s]+(?:[.,]\d{1,2})?", text)
    if match and ("руб" in text.casefold() or "₽" in text):
        raw = match.group(0).replace(" ", "").replace(",", ".")
        try:
            amount = float(raw)
        except ValueError:
            return text
        if amount.is_integer():
            return f"{int(amount):,}".replace(",", " ") + " ₽"
        return f"{amount:,.2f}".replace(",", " ").replace(".", ",") + " ₽"
    return text


def _parse_search_deals(html: str, region: str = "ru") -> list[dict[str, Any]]:
    """Parse the public Steam Store search page (specials=1)."""
    import html as html_module

    deals: list[dict[str, Any]] = []
    for block in re.split(r'<a href="https://store\.steampowered\.com/app/', html)[1:]:
        appid_match = re.search(r'data-ds-appid="(\d+)"', block)
        title_match = re.search(r'<span class="title">(.*?)</span>', block, re.S)
        percent_match = re.search(r'discount_pct"[^>]*>\s*-\s*(\d+)\s*%', block)
        final_match = re.search(r'discount_final_price">(.*?)</div>', block, re.S)
        original_match = re.search(r'discount_original_price">(.*?)</div>', block, re.S)
        if not (appid_match and title_match and percent_match):
            continue
        title = html_module.unescape(re.sub(r"<[^>]+>", "", title_match.group(1)))
        title = " ".join(title.split())
        if not title:
            continue
        final_raw = html_module.unescape(final_match.group(1)) if final_match else ""
        original_raw = html_module.unescape(original_match.group(1)) if original_match else ""
        appid = int(appid_match.group(1))
        deals.append(
            {
                "appid": appid,
                "name": title,
                "discount": int(percent_match.group(1)),
                "final": _search_price(final_raw),
                "original": _search_price(original_raw),
                "link": f"https://store.steampowered.com/app/{appid}/",
            }
        )
    return deals


def fetch_deals(limit: int = 5, region: str = "ru") -> list[dict[str, Any]]:
    """Public Steam Store discounts. No Steam account or Web API key is used.

    ``featuredcategories`` is capped at ten items; the Store search endpoint
    supplies a much larger pool (up to 100 rows per request), which is what
    lets the user request up to 50 discounts.
    """
    headers = {"User-Agent": "DekstorV2/2.6 (+https://github.com/Freresk/dekstor-v2)"}
    wanted = max(1, min(50, int(limit)))
    deals: list[dict[str, Any]] = []
    errors: list[str] = []
    # Curated top specials.
    try:
        response = httpx.get(
            "https://store.steampowered.com/api/featuredcategories",
            params={"cc": region, "l": "russian"},
            timeout=12.0,
            headers=headers,
        )
        response.raise_for_status()
        items = ((response.json().get("specials") or {}).get("items") or [])
        for item in items:
            try:
                discount = int(item.get("discount_percent") or 0)
            except (TypeError, ValueError):
                discount = 0
            appid = item.get("id")
            if discount <= 0 or not item.get("discounted") or not appid:
                continue
            currency = str(item.get("currency") or "")
            deals.append(
                {
                    "appid": int(appid),
                    "name": " ".join(str(item.get("name") or "Игра").split()),
                    "discount": discount,
                    "final": _format_price(item.get("final_price"), currency),
                    "original": _format_price(item.get("original_price"), currency),
                    "link": f"https://store.steampowered.com/app/{int(appid)}/",
                }
            )
    except Exception as exc:
        errors.append(f"featuredcategories: {exc}")
        log.debug("Steam featured specials failed: %s", exc)
    # Larger search pool: up to 100 discounted rows, then sort by percent.
    try:
        response = httpx.get(
            "https://store.steampowered.com/search/results/",
            params={
                "query": "",
                "start": 0,
                "count": 100,
                "sort_by": "Price_Drop",
                "specials": 1,
                "infinite": 1,
                "cc": region,
                "l": "russian",
            },
            timeout=18.0,
            headers=headers,
        )
        response.raise_for_status()
        payload = response.json()
        deals.extend(_parse_search_deals(str(payload.get("results_html") or ""), region))
    except Exception as exc:
        errors.append(f"search: {exc}")
        log.debug("Steam search deals failed: %s", exc)
    deduped: dict[int, dict[str, Any]] = {}
    for deal in deals:
        existing = deduped.get(deal["appid"])
        if existing is None or deal["discount"] > existing["discount"]:
            deduped[deal["appid"]] = deal
    result = sorted(deduped.values(), key=lambda item: item["discount"], reverse=True)
    if not result and errors:
        raise SteamError(f"Не удалось получить скидки Steam: {'; '.join(errors)[:300]}")
    return result[:wanted]


def test_steam(api_key: str, steam_id: str) -> str:
    if not api_key:
        raise SteamError("Steam Web API key не задан.")
    resolved = resolve_steam_id(api_key, steam_id)
    with httpx.Client() as client:
        _get(
            client,
            "IPlayerService/GetRecentlyPlayedGames/v1/",
            {"key": api_key, "steamid": resolved, "count": 1},
        )
    return f"Steam: ключ и SteamID {resolved} приняты."
