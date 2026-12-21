"""Read-only IMAP mail reader (Yandex Mail / Mail.ru and compatible)."""

from __future__ import annotations

import email
import imaplib
import logging
import ssl
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from typing import Any

log = logging.getLogger(__name__)


class EmailError(RuntimeError):
    pass


def _decode(value: Any) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(str(value)))).replace("\r", " ").replace("\n", " ").strip()
    except Exception:
        return str(value).strip()


def _date(value: Any) -> str:
    if not value:
        return ""
    try:
        parsed = parsedate_to_datetime(str(value))
        return parsed.strftime("%d.%m %H:%M")
    except Exception:
        return str(value)[:40]


def fetch_mail(
    host: str,
    port: int,
    username: str,
    password: str,
    limit: int = 5,
    days: int = 1,
    unread_only: bool = True,
) -> list[dict[str, Any]]:
    """Fetch only sender/subject/date headers. Messages stay unread."""
    if not host or not username or not password:
        raise EmailError("Не заполнены сервер, логин или пароль приложения.")
    host = host.strip()
    port = int(port or 993)
    if not str(host).isascii():
        raise EmailError("Имя IMAP-сервера должно быть латинским, например imap.yandex.ru.")
    since = (datetime.now() - timedelta(days=max(1, int(days)))).strftime("%d-%b-%Y")
    criteria = f"(UNSEEN SINCE {since})" if unread_only else f"(SINCE {since})"
    mail = None
    try:
        mail = imaplib.IMAP4_SSL(
            host, port, ssl_context=ssl.create_default_context(), timeout=15
        )
        mail.login(username, password)
        typ, _ = mail.select("INBOX", readonly=True)
        if typ != "OK":
            raise EmailError("Не удалось открыть папку «Входящие» (INBOX).")
        typ, data = mail.search(None, criteria)
        if typ != "OK":
            raise EmailError("IMAP-сервер отклонил поиск писем.")
        ids = (data[0] if data else b"").split()
        ids = ids[-max(1, int(limit)) :]
        result: list[dict[str, Any]] = []
        for number in reversed(ids):
            typ, fetched = mail.fetch(
                number, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])"
            )
            if typ != "OK" or not fetched:
                continue
            raw = b""
            for part in fetched:
                if isinstance(part, tuple) and part[1]:
                    raw = part[1]
                    break
            if not raw:
                continue
            message = email.message_from_bytes(raw)
            result.append(
                {
                    "from": _decode(message.get("From")),
                    "subject": _decode(message.get("Subject")) or "(без темы)",
                    "date": _date(message.get("Date")),
                }
            )
        return result
    except EmailError:
        raise
    except imaplib.IMAP4.error as exc:
        text = str(exc)
        lowered = text.lower()
        if "imap is disabled" in lowered:
            raise EmailError(
                "IMAP отключён в настройках почты. Включите доступ почтовым клиентам "
                "(Яндекс: Настройки → Почтовые программы → IMAP) и создайте пароль приложения заново."
            ) from exc
        if "AUTHENTICATIONFAILED" in text.upper() or "authentication" in lowered:
            raise EmailError(
                "Почта не приняла логин или пароль. Проверьте: 1) в настройках почты включён IMAP; "
                "2) пароль создан именно для Почты, а не для входа в аккаунт; "
                "3) логин — полный email. Обычный пароль не подойдёт."
            ) from exc
        raise EmailError(f"Ошибка IMAP: {text[:180]}") from exc
    except (OSError, TimeoutError) as exc:
        raise EmailError(f"Не удалось подключиться к {host}:{port}: {exc}") from exc
    except Exception as exc:
        raise EmailError(f"Ошибка чтения почты: {exc}") from exc
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass


def test_mail(host: str, port: int, username: str, password: str) -> str:
    """Login and close; does not fetch or change any messages."""
    mail = None
    try:
        mail = imaplib.IMAP4_SSL(
            host, int(port or 993), ssl_context=ssl.create_default_context(), timeout=15
        )
        mail.login(username, password)
        mail.select("INBOX", readonly=True)
        return "Подключение к почте успешно."
    except imaplib.IMAP4.error as exc:
        text = str(exc)
        if "imap is disabled" in text.lower():
            raise EmailError(
                "IMAP отключён в настройках почты. Яндекс: Настройки → Почтовые программы → "
                "разрешить доступ почтовым клиентам; затем создайте новый пароль приложения."
            ) from exc
        raise EmailError(
            "Почта не приняла логин или пароль приложения. Проверьте, что IMAP включён "
            "и пароль создан именно для Почты (полный email в логине)."
        ) from exc
    except Exception as exc:
        raise EmailError(f"Не удалось подключиться: {exc}") from exc
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass
