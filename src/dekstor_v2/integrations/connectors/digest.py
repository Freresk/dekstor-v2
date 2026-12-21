"""Local daily digest built from opt-in connectors.  No LLM or cloud is used."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Callable

from .email_imap import EmailError, fetch_mail, test_mail
from .news import NewsError, fetch_news
from .steam import SteamError, fetch_deals, fetch_steam, test_steam
from .weather import WeatherError, fetch_weather, geocode

log = logging.getLogger(__name__)

STEAM_SECRET = "connector:steam:api-key"


def email_secret_name(account_id: str) -> str:
    return f"connector:email:{account_id}:password"


_MONTHS = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]


def _md(value: str) -> str:
    """Escape untrusted text before putting it into a markdown chat bubble."""
    text = " ".join(str(value or "").split())
    for char in ("\\", "`", "*", "_", "[", "]", "<", ">"):
        text = text.replace(char, "\\" + char)
    return text


class ConnectorService:
    def __init__(self, config_provider: Callable[[], Any], secret_store) -> None:
        self.config_provider = config_provider
        self.secret_store = secret_store

    def _config(self):
        return self.config_provider().connectors

    # ------------------------------------------------------------------
    # Secrets
    # ------------------------------------------------------------------
    def email_password(self, account_id: str) -> str | None:
        try:
            return self.secret_store.get_secret(email_secret_name(account_id))
        except Exception:
            return None

    def set_email_password(self, account_id: str, password: str) -> None:
        self.secret_store.set_secret(email_secret_name(account_id), password)

    def delete_email_password(self, account_id: str) -> None:
        self.secret_store.delete_secret(email_secret_name(account_id))

    def steam_key(self) -> str:
        try:
            return self.secret_store.get_secret(STEAM_SECRET) or ""
        except Exception:
            return ""

    def set_steam_key(self, key: str) -> None:
        self.secret_store.set_secret(STEAM_SECRET, key)

    # ------------------------------------------------------------------
    # Tests used by settings
    # ------------------------------------------------------------------
    def test_email(self, host: str, port: int, username: str, password: str) -> str:
        return test_mail(host, port, username, password)

    def test_steam(self, api_key: str, steam_id: str) -> str:
        return test_steam(api_key, steam_id)

    def geocode_city(self, city: str) -> dict[str, Any]:
        return geocode(city)

    def has_sources(self) -> bool:
        cfg = self._config()
        return bool(
            (cfg.news_enabled and cfg.news_feeds)
            or (cfg.weather_enabled and cfg.weather_city)
            or (cfg.email_enabled and any(account.enabled for account in cfg.email_accounts))
            or (cfg.steam_enabled and cfg.steam_id)
            or cfg.steam_deals_enabled
        )

    # ------------------------------------------------------------------
    # Digest
    # ------------------------------------------------------------------
    def build_digest(self) -> tuple[str, list[str]]:
        cfg = self._config()
        now = datetime.now()
        sections: list[str] = []
        errors: list[str] = []
        summary: list[str] = []
        counters: dict[str, int] = {"news": 0, "emails": 0, "games": 0, "deals": 0}

        if cfg.weather_enabled and cfg.weather_city.strip():
            try:
                _, text = fetch_weather(
                    cfg.weather_city, cfg.weather_lat, cfg.weather_lon
                )
                sections.append(f"### 🌤 Погода\n\n> {_md(text)}")
                summary.append("🌤 Погода")
            except Exception as exc:
                errors.append(f"Погода: {exc}")

        if cfg.news_enabled and cfg.news_feeds:
            try:
                entries, feed_errors = fetch_news(cfg.news_feeds, cfg.news_limit)
                lines = ["### 📰 Новости"]
                if entries:
                    for index, item in enumerate(entries, start=1):
                        title = _md(item["title"])
                        link = str(item.get("link") or "").strip()
                        source = _md(item.get("source", ""))
                        if link.startswith(("http://", "https://")):
                            link = link.replace(" ", "%20").replace(")", "%29")
                            lines.append(f"{index}. [{title}]({link}) — *{source}*")
                        else:
                            lines.append(f"{index}. {title} — *{source}*")
                    counters["news"] = len(entries)
                else:
                    lines.append("_Новых материалов не найдено._")
                sections.append("\n".join(lines))
                summary.append(f"📰 Новости: {counters['news']}")
                errors.extend(feed_errors[:2])
            except Exception as exc:
                errors.append(f"Новости: {exc}")

        email_attempted = False
        if cfg.email_enabled and cfg.email_accounts:
            for account in cfg.email_accounts:
                if not account.enabled or not account.email:
                    continue
                email_attempted = True
                label = _md(account.label or account.email)
                try:
                    password = self.email_password(account.id) or ""
                    if not password:
                        errors.append(f"Почта «{account.label or account.email}»: пароль приложения не сохранён.")
                        continue
                    messages = fetch_mail(
                        account.imap_host,
                        account.imap_port,
                        account.username or account.email,
                        password,
                        limit=cfg.email_limit,
                        days=cfg.email_days,
                        unread_only=cfg.email_unread_only,
                    )
                    lines = [f"### ✉️ Почта — {label}"]
                    if messages:
                        for item in messages:
                            lines.append(
                                f"• **{_md(item['from'])}** — {_md(item['subject'])}"
                                + (f" · _{_md(item['date'])}_" if item.get("date") else "")
                            )
                        counters["emails"] += len(messages)
                    else:
                        lines.append("_Новых писем за выбранный период нет._")
                    sections.append("\n".join(lines))
                except EmailError as exc:
                    errors.append(f"Почта «{account.label or account.email}»: {exc}")
                except Exception as exc:
                    errors.append(f"Почта «{account.label or account.email}»: {exc}")
            if email_attempted:
                summary.append(f"✉️ Почта: {counters['emails']}")

        if cfg.steam_enabled and cfg.steam_id:
            try:
                api_key = self.steam_key()
                data = fetch_steam(api_key, cfg.steam_id, cfg.steam_limit)
                lines = ["### 🎮 Мои игры Steam"]
                if data.get("recent_hidden"):
                    lines.append(
                        "_Недавняя активность скрыта настройками Steam; показываю игры из библиотеки._"
                    )
                if data.get("games"):
                    lines.extend(f"• {_md(game)}" for game in data["games"])
                    counters["games"] = len(data["games"])
                else:
                    lines.append(
                        "_Steam не вернул игры: библиотека и недавняя активность закрыты "
                        "настройками приватности либо игры ещё не запускались._"
                    )
                if data.get("news"):
                    lines.append("")
                    lines.append("**Новости игр**")
                    lines.extend(f"• {_md(item)}" for item in data["news"])
                sections.append("\n".join(lines))
                summary.append(f"🎮 Игры: {counters['games']}")
            except SteamError as exc:
                errors.append(f"Steam: {exc}")
            except Exception as exc:
                errors.append(f"Steam: {exc}")

        if getattr(cfg, "steam_deals_enabled", False):
            try:
                deals = fetch_deals(getattr(cfg, "steam_deals_limit", 5))
                lines = [f"### 🏷 Скидки Steam — {len(deals)}"]
                if deals:
                    for deal in deals:
                        price = deal["final"]
                        old = deal["original"]
                        price_text = f"{price} · было {old}" if old and price else price
                        lines.append(
                            f"• **[{_md(deal['name'])}]({deal['link']})** — "
                            f"**−{deal['discount']}%** · {price_text}"
                        )
                    counters["deals"] = len(deals)
                else:
                    lines.append("_Сейчас активных скидок не найдено._")
                sections.append("\n".join(lines))
                summary.append(f"🏷 Скидки: {counters['deals']}")
            except Exception as exc:
                errors.append(f"Скидки Steam: {exc}")

        if not sections:
            body = (
                "### ⚙️ Источники пока не настроены\n\n"
                "Откройте **Настройки → Подключения** и включите новости, погоду, почту или "
                "Steam. Новости, погода и скидки Steam не требуют аккаунтов; для почты "
                "нужен пароль приложения, для своих игр Steam — Web API key."
            )
        else:
            body = "\n\n---\n\n".join(sections)
        title = f"## 📊 Сводка дня — {now.day} {_MONTHS[now.month - 1]}, {now.strftime('%H:%M')}"
        if summary:
            title += "\n\n**Кратко:** " + " · ".join(summary)
        if errors:
            body += (
                "\n\n---\n\n### ⚠️ Не удалось получить\n\n"
                + "\n".join(f"• {_md(error)}" for error in errors[:5])
            )
        for error in errors:
            log.warning("Digest source error: %s", error)
        log.info(
            "Digest built: sections=%d news=%d emails=%d games=%d deals=%d errors=%d",
            len(sections),
            counters["news"],
            counters["emails"],
            counters["games"],
            counters["deals"],
            len(errors),
        )
        return title + "\n\n" + body, errors
