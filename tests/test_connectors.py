from __future__ import annotations

from types import SimpleNamespace

from dekstor_v2.integrations.connectors import ConnectorService
import dekstor_v2.integrations.connectors.steam as steam_module
from dekstor_v2.integrations.connectors.steam import _parse_search_deals, _search_price, normalize_steam_id
from dekstor_v2.settings.config import AppConfig
from dekstor_v2.settings.secrets import MemorySecretStore


def test_generic_secret_store():
    store = MemorySecretStore("deepseek-key")
    store.set_secret("connector:steam:api-key", "steam-key")
    assert store.get_api_key() == "deepseek-key"
    assert store.get_secret("connector:steam:api-key") == "steam-key"
    store.delete_secret("connector:steam:api-key")
    assert store.get_secret("connector:steam:api-key") is None
    assert store.get_api_key() == "deepseek-key"


def test_steam_id_normalization():
    assert normalize_steam_id("76561198000000000") == "76561198000000000"
    assert normalize_steam_id("https://steamcommunity.com/id/someone/") == "someone"
    assert normalize_steam_id("https://steamcommunity.com/profiles/76561198000000000") == "76561198000000000"


def test_steam_search_price_parsing():
    assert _search_price("2 339 руб") == "2 339 ₽"
    assert _search_price("233,40 руб") == "233,40 ₽"
    html = (
        '<a href="https://store.steampowered.com/app/1493640/x/" data-ds-appid="1493640">'
        '<span class="title">Banishers: Ghosts of New Eden</span>'
        '<div class="discount_pct" aria-hidden="true">-92%</div>'
        '<div class="discount_original_price">2958 руб</div>'
        '<div class="discount_final_price">233,40 руб</div></a>'
    )
    deals = _parse_search_deals(html)
    assert deals == [
        {
            "appid": 1493640,
            "name": "Banishers: Ghosts of New Eden",
            "discount": 92,
            "final": "233,40 ₽",
            "original": "2 958 ₽",
            "link": "https://store.steampowered.com/app/1493640/",
        }
    ]


def test_steam_deals_are_parsed_without_key(monkeypatch):
    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "specials": {
                    "items": [
                        {
                            "id": 10, "name": "Game A", "discounted": True,
                            "discount_percent": 75, "original_price": 80000,
                            "final_price": 20000, "currency": "RUB",
                        },
                        {
                            "id": 11, "name": "Not discounted", "discounted": False,
                            "discount_percent": 0, "original_price": 50000,
                            "final_price": 50000, "currency": "RUB",
                        },
                        {
                            "id": 12, "name": "Game B", "discounted": True,
                            "discount_percent": 50, "original_price": 120000,
                            "final_price": 60000, "currency": "RUB",
                        },
                    ]
                }
            }

    monkeypatch.setattr(steam_module.httpx, "get", lambda *a, **k: FakeResponse())
    deals = steam_module.fetch_deals(2)
    assert len(deals) == 2
    assert deals[0]["name"] == "Game A"
    assert deals[0]["discount"] == 75
    assert deals[0]["final"] == "200 ₽"
    assert deals[0]["original"] == "800 ₽"
    assert deals[0]["link"] == "https://store.steampowered.com/app/10/"
    assert deals[1]["name"] == "Game B"


def test_steam_falls_back_to_library_when_recent_activity_hidden(monkeypatch):
    def fake_get(client, path, params):
        if "GetRecentlyPlayedGames" in path:
            return {"total_count": 0}
        if "GetOwnedGames" in path:
            return {
                "games": [
                    {"appid": 730, "name": "Counter-Strike 2", "playtime_forever": 1200},
                    {"appid": 394360, "name": "Hearts of Iron IV", "playtime_forever": 600},
                ]
            }
        if "GetNewsForApp" in path:
            return {"newsitems": [{"title": "Новость игры"}]}
        return {"success": 1, "steamid": "76561199056094920"}

    monkeypatch.setattr(steam_module, "_get", fake_get)
    data = steam_module.fetch_steam("key", "76561199056094920", 2)
    assert data["source"] == "owned"
    assert data["recent_hidden"] is True
    assert data["games"] == ["Counter-Strike 2 — 20.0 ч всего", "Hearts of Iron IV — 10.0 ч всего"]
    assert data["news"] == [
        "Counter-Strike 2: Новость игры",
        "Hearts of Iron IV: Новость игры",
    ]


def test_digest_without_sources_explains_setup():
    config = AppConfig()
    config.connectors.news_enabled = False
    config.connectors.weather_enabled = False
    config.connectors.steam_deals_enabled = False
    service = ConnectorService(lambda: config, MemorySecretStore())
    assert not service.has_sources()
    text, errors = service.build_digest()
    assert errors == []
    assert "Настройки → Подключения" in text
    assert "Web API key" in text


def test_digest_sections_are_local_and_marked_up():
    config = AppConfig()
    config.connectors.news_enabled = False
    config.connectors.weather_enabled = False
    config.connectors.steam_deals_enabled = False
    config.connectors.email_enabled = True
    config.connectors.email_accounts = [
        SimpleNamespace(id="a1", label="Личная", email="user@example.com", imap_host="imap.example.com", imap_port=993, username="", enabled=False)
    ]
    service = ConnectorService(lambda: config, MemorySecretStore())
    text, errors = service.build_digest()
    assert "Источники пока не настроены" in text
    assert errors == []
