"""VK Bots Long Poll remote-control gateway.

Security model
--------------
* The bot token lives in Windows Credential Manager; only a paired VK user
  (allowlist) may issue commands.
* Pairing uses a short-lived, single-use code generated locally in Dekstor.
* Every incoming message is a private dialog with the community; group chats
  and messages from other users are rejected.
* Dangerous actions are confirmed in the same VK conversation before they run.
  The confirmation is bound to the VK user, nonce and command, and expires.
* The transport never exposes a listening socket: the PC only makes outbound
  HTTPS requests to VK.
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import re
import secrets as py_secrets
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

log = logging.getLogger(__name__)

API_BASE = "https://api.vk.com/method/"
DEFAULT_API_VERSION = "5.199"
_PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_PAIRING_TTL_SECONDS = 1800
_CONFIRM_TIMEOUT_SECONDS = 120
_CONFIRM_ATTEMPTS_LIMIT = 6

ConfirmCallback = Callable[[str, str], Awaitable[bool]]


@dataclass
class RemoteCommand:
    text: str
    attachments: list[Path] = field(default_factory=list)


@dataclass
class RemoteReply:
    text: str
    attachments: list[Path] = field(default_factory=list)


CommandHandler = Callable[[RemoteCommand, ConfirmCallback], Awaitable[Any]]
BoundCallback = Callable[[int], None]
LogCallback = Callable[[str, bool], None]
_MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024

_FATAL_API_CODES = {5, 15, 100, 113}
_CONFIRM_YES = {
    "да", "подтвердить", "подтверждаю", "подтверди", "ок", "ok", "yes",
    "+", "1", "да подтвердить", "подтверждаю действие",
}
_CONFIRM_NO = {"нет", "отмена", "отменить", "no", "0", "-", "cancel"}


class VKApiError(RuntimeError):
    def __init__(self, method: str, code: int, message: str) -> None:
        self.method = method
        self.code = code
        self.message = message
        super().__init__(f"VK API {method}: {code} — {message}")


class VKClient:
    """Minimal async VK API client for community bots (Long Poll)."""

    def __init__(
        self,
        token: str,
        api_version: str = DEFAULT_API_VERSION,
        *,
        api_base: str = API_BASE,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._token = token
        self._version = api_version
        self._api_base = api_base.rstrip("/") + "/"
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(40.0, connect=10.0)
        )
        self._owns_client = http_client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        client: httpx.AsyncClient | None = None,
    ) -> Any:
        data = {k: v for k, v in params.items() if v is not None}
        data["access_token"] = self._token
        data["v"] = self._version
        http = client or self._client
        try:
            response = await http.post(self._api_base + method, data=data)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise VKApiError(method, 0, f"сетевая ошибка: {exc}") from exc
        if not isinstance(payload, dict):
            raise VKApiError(method, 0, "некорректный ответ VK")
        error = payload.get("error")
        if isinstance(error, dict):
            raise VKApiError(
                method,
                int(error.get("error_code") or 0),
                str(error.get("error_msg") or "неизвестная ошибка VK"),
            )
        return payload.get("response")

    async def get_long_poll_server(self, group_id: int) -> tuple[str, str, str]:
        response = await self._call(
            "groups.getLongPollServer", {"group_id": int(group_id)}
        )
        if not isinstance(response, dict):
            raise VKApiError("groups.getLongPollServer", 0, "пустой ответ")
        server = str(response.get("server") or "")
        key = str(response.get("key") or "")
        ts = str(response.get("ts") or "")
        if not server or not key or not ts:
            raise VKApiError("groups.getLongPollServer", 0, "неполный ответ Long Poll")
        return server, key, ts

    async def poll(
        self, server: str, key: str, ts: str, *, wait: int = 25
    ) -> dict[str, Any]:
        params = {"act": "a_check", "key": key, "ts": ts, "wait": int(wait)}
        try:
            response = await self._client.get(server, params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise VKApiError("longpoll", 0, f"сетевая ошибка: {exc}") from exc
        if not isinstance(payload, dict):
            raise VKApiError("longpoll", 0, "некорректный ответ Long Poll")
        return payload

    async def download(
        self, url: str, destination: Path, *, max_bytes: int = _MAX_ATTACHMENT_BYTES
    ) -> Path:
        """Download a VK attachment (photo/document) to a local temporary file."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        # A separate short-lived client avoids sharing the connection pool with
        # the long-lived Long Poll request (VK's upload/CDN endpoints behave
        # badly when multiplexed on that client).
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(40.0, connect=10.0), follow_redirects=True
            ) as http:
                async with http.stream("GET", url) as response:
                    response.raise_for_status()
                    declared = int(response.headers.get("content-length") or 0)
                    if declared and declared > max_bytes:
                        raise VKApiError("download", 0, "вложение слишком большое")
                    with destination.open("wb") as handle:
                        async for chunk in response.aiter_bytes():
                            total += len(chunk)
                            if total > max_bytes:
                                raise VKApiError("download", 0, "вложение слишком большое")
                            handle.write(chunk)
        except VKApiError:
            destination.unlink(missing_ok=True)
            raise
        except (httpx.HTTPError, OSError, ValueError) as exc:
            destination.unlink(missing_ok=True)
            raise VKApiError("download", 0, f"не удалось скачать вложение: {exc}") from exc
        return destination

    async def upload_message_photo(self, path: Path, peer_id: int) -> str:
        """Upload a photo for a VK message and return ``photo<owner>_<id>``.

        VK's upload server occasionally returns an HTTP 200 error body or a
        response without ``photo``; retry the whole upload/save sequence a few
        times with a short backoff before reporting the error.
        """
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        last_error = ""
        for attempt in range(4):
            try:
                # VK's upload endpoints intermittently return an empty "photo"
                # when the request shares a connection pool with an active
                # Long Poll request.  Use a dedicated short-lived client.
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(40.0, connect=10.0)
                ) as upload_http:
                    upload = await self._call(
                        "photos.getMessagesUploadServer",
                        {"peer_id": int(peer_id)},
                        client=upload_http,
                    )
                    upload_url = str((upload or {}).get("upload_url") or "")
                    if not upload_url:
                        raise VKApiError(
                            "photos.getMessagesUploadServer", 0, "VK не вернул upload_url"
                        )
                    try:
                        response = await upload_http.post(
                            upload_url,
                            files={"photo": (path.name, path.read_bytes(), mime)},
                        )
                        response.raise_for_status()
                        uploaded = response.json()
                    except (httpx.HTTPError, OSError, ValueError) as exc:
                        raise VKApiError("photo upload", 0, f"не удалось загрузить фото: {exc}") from exc
                    if not isinstance(uploaded, dict):
                        raise VKApiError("photo upload", 0, "некорректный ответ загрузки фото")
                    if uploaded.get("error"):
                        raise VKApiError(
                            "photo upload",
                            int((uploaded.get("error") or {}).get("error_code") or 0),
                            str((uploaded.get("error") or {}).get("error_msg") or uploaded.get("error")),
                        )
                    if not uploaded.get("photo"):
                        raise VKApiError(
                            "photo upload", 0, f"VK не вернул photo (keys={sorted(uploaded)})"
                        )
                    saved = await self._call(
                        "photos.saveMessagesPhoto",
                        {
                            "photo": uploaded.get("photo"),
                            "server": uploaded.get("server"),
                            "hash": uploaded.get("hash"),
                        },
                        client=upload_http,
                    )
                if not isinstance(saved, list) or not saved:
                    raise VKApiError("photos.saveMessagesPhoto", 0, "VK не сохранил фото")
                first = saved[0] if isinstance(saved[0], dict) else {}
                owner_id = first.get("owner_id")
                photo_id = first.get("id")
                if owner_id is None or photo_id is None:
                    raise VKApiError("photos.saveMessagesPhoto", 0, "VK не вернул owner_id/id фото")
                access_key = str(first.get("access_key") or "")
                suffix = f"_{access_key}" if access_key else ""
                return f"photo{owner_id}_{photo_id}{suffix}"
            except VKApiError as exc:
                last_error = str(exc)
                log.warning("VK remote: photo upload attempt %d failed: %s", attempt + 1, exc)
                if attempt < 3:
                    await asyncio.sleep(0.8 * (attempt + 1))
        raise VKApiError("photo upload", 0, last_error or "не удалось загрузить фото")

    async def send_message(
        self,
        peer_id: int,
        text: str,
        *,
        keyboard: dict[str, Any] | None = None,
        attachment: str | None = None,
    ) -> Any:
        params: dict[str, Any] = {
            "peer_id": int(peer_id),
            "message": text[:9000],
            "random_id": py_secrets.randbelow(2_000_000_000) + 1,
            "disable_mentions": 1,
        }
        if keyboard is not None:
            params["keyboard"] = json.dumps(keyboard, ensure_ascii=False)
        if attachment:
            params["attachment"] = attachment
        return await self._call("messages.send", params)

    async def answer_callback(
        self, event_id: str, user_id: int, peer_id: int, text: str
    ) -> None:
        event_data = json.dumps(
            {"type": "show_snackbar", "text": text}, ensure_ascii=False
        )
        await self._call(
            "messages.sendMessageEventAnswer",
            {
                "event_id": event_id,
                "user_id": int(user_id),
                "peer_id": int(peer_id),
                "event_data": event_data,
            },
        )


@dataclass
class _PendingConfirmation:
    nonce: str
    user_id: int
    peer_id: int
    future: asyncio.Future[bool]
    expires_at: float


def _text_of_event(update: dict[str, Any]) -> str:
    return str(update.get("type") or "")


def _pairing_code() -> str:
    return "".join(py_secrets.choice(_PAIRING_ALPHABET) for _ in range(8))


class VKRemoteService:
    """Long-polling VK bot gateway with pairing and remote confirmations."""

    def __init__(
        self,
        *,
        config_provider: Callable[[], Any],
        token: str,
        on_command: CommandHandler,
        on_bound: BoundCallback | None = None,
        on_log: LogCallback | None = None,
        client: Any | None = None,
        pairing_code: str | None = None,
        pairing_ttl: int = _PAIRING_TTL_SECONDS,
        confirm_timeout: int = _CONFIRM_TIMEOUT_SECONDS,
        poll_wait: int = 25,
    ) -> None:
        self._config_provider = config_provider
        self._token = (token or "").strip()
        self._on_command = on_command
        self._on_bound = on_bound
        self._on_log = on_log
        self._client = client
        self._owns_client = client is None
        self._poll_wait = max(1, int(poll_wait))
        self._confirm_timeout = confirm_timeout
        self._pairing_ttl = pairing_ttl
        self._pairing_code = (pairing_code or _pairing_code()).upper()
        self._pairing_expires = time.time() + pairing_ttl
        self._bad_code_attempts: dict[int, list[float]] = {}
        self._stop = threading.Event()
        self._command_task: asyncio.Task[Any] | None = None
        self._pending: _PendingConfirmation | None = None
        self._seen_message_ids: list[int] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._connected = False
        self._last_error = ""
        self._last_notice = 0.0

        try:
            self._allowed_user_id = int(config_provider().remote.vk_allowed_user_id or 0)
        except Exception:
            self._allowed_user_id = 0

    # ------------------------------------------------------------------
    # Public diagnostics
    # ------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def allowed_user_id(self) -> int:
        try:
            configured = int(self._config_provider().remote.vk_allowed_user_id or 0)
            if configured:
                self._allowed_user_id = configured
        except Exception:
            pass
        return self._allowed_user_id

    @property
    def pairing_code(self) -> str:
        """Current one-time pairing code; empty once an account is bound."""
        if self.allowed_user_id:
            return ""
        if time.time() >= self._pairing_expires:
            self.rotate_pairing_code()
        return self._pairing_code

    def rotate_pairing_code(self) -> str:
        self._pairing_code = _pairing_code()
        self._pairing_expires = time.time() + self._pairing_ttl
        return self._pairing_code

    def stop(self) -> None:
        self._stop.set()

    async def send_photo(self, path: Path, caption: str = "", *, peer_id: int | None = None) -> bool:
        """Send a screenshot/photo to the paired user (used by /watch)."""
        peer = int(peer_id or self.allowed_user_id or 0)
        if not peer:
            return False
        if self._client is None:
            return False
        return await self._send(peer, caption, attachments=[Path(path)])

    # ------------------------------------------------------------------
    # Logging / sending helpers
    # ------------------------------------------------------------------
    def _notify(self, message: str, success: bool = True) -> None:
        log.info("VK remote: %s", message) if success else log.warning("VK remote: %s", message)
        if self._on_log is not None:
            try:
                self._on_log(message, success)
            except Exception:
                log.debug("VK remote on_log failed", exc_info=True)

    async def _send(
        self,
        peer_id: int,
        text: str,
        *,
        keyboard: dict[str, Any] | None = None,
        attachments: list[Path] | None = None,
    ) -> bool:
        if self._client is None:
            return False
        text = (text or "").strip() or ("Готово." if not attachments else "")
        attachment_ids: list[str] = []
        upload_error = ""
        for path in attachments or []:
            try:
                token = await self._client.upload_message_photo(Path(path), peer_id)
                if token:
                    attachment_ids.append(str(token))
            except Exception as exc:
                upload_error = str(exc)
                log.warning("VK remote: photo upload failed: %s", exc)
        if upload_error:
            note = f"Не удалось отправить изображение: {upload_error}"
            text = (text + "\n\n" + note).strip()
        attachment = ",".join(attachment_ids) or None
        if attachment is None and text.strip() in {"", "Готово."}:
            text = "Готово."
        # VK messages.send accepts up to 9000 characters.  Split long replies
        # and only attach keyboard/photo to the first chunk.
        chunks = [text[i : i + 4500] for i in range(0, len(text), 4500)] or [""]
        for index, chunk in enumerate(chunks):
            use_keyboard = keyboard if index == 0 else None
            use_attachment = attachment if index == 0 else None
            if not chunk and use_attachment is None and use_keyboard is None:
                continue
            try:
                kwargs: dict[str, Any] = {"keyboard": use_keyboard}
                if use_attachment is not None:
                    kwargs["attachment"] = use_attachment
                await self._client.send_message(peer_id, chunk, **kwargs)
            except Exception as exc:
                if use_keyboard is not None:
                    # "Возможности ботов" may be disabled for the community;
                    # text replies and text confirmations still work.
                    log.warning("VK remote: keyboard send failed, retrying as text: %s", exc)
                    try:
                        retry_kwargs: dict[str, Any] = {"keyboard": None}
                        if use_attachment is not None:
                            retry_kwargs["attachment"] = use_attachment
                        await self._client.send_message(peer_id, chunk, **retry_kwargs)
                        continue
                    except Exception as retry_exc:
                        exc = retry_exc
                log.warning("VK remote: send failed: %s", exc)
                return False
        return True

    def _help_text(self) -> str:
        return (
            "Dekstor VK remote\n\n"
            "Примеры команд:\n"
            "• который час\n"
            "• открой YouTube\n"
            "• введи текст привет и отправь\n"
            "• нажми кнопку следующее видео\n"
            "• открой третью ссылку\n"
            "• сделай скриншот\n\n"
            "Команды выполняются на привязанном ПК. Опасные действия "
            "(закрыть/удалить/установить/оплатить/выключить и т.п.) "
            "попросят подтверждение здесь, в чате.\n\n"
            "Команды: /id — ваш VK ID, /status — состояние, /cancel — отменить подтверждение."
        )

    # ------------------------------------------------------------------
    # Pairing / allowlist
    # ------------------------------------------------------------------
    def _check_pairing_code(self, raw: str) -> bool:
        code = (raw or "").strip().upper()
        if not code or time.time() >= self._pairing_expires:
            return False
        return py_secrets.compare_digest(code, self._pairing_code)

    def _pairing_rate_limited(self, user_id: int) -> bool:
        now = time.time()
        attempts = [t for t in self._bad_code_attempts.get(user_id, []) if now - t < 600]
        self._bad_code_attempts[user_id] = attempts
        return len(attempts) >= _CONFIRM_ATTEMPTS_LIMIT

    async def _bind_user(self, user_id: int, peer_id: int) -> None:
        self._allowed_user_id = int(user_id)
        self._pairing_expires = 0.0
        if self._on_bound is not None:
            try:
                self._on_bound(int(user_id))
            except Exception:
                log.exception("VK remote: on_bound callback failed")
        log.info("VK remote: paired with VK user_id=%s", user_id)
        await self._send(peer_id, "Готово — этот аккаунт привязан к ПК. Можно отправлять команды. /help — подсказка.")
        self._notify(f"VK remote: аккаунт VK ID {user_id} привязан к ПК.", True)

    async def _handle_pairing(self, user_id: int, peer_id: int, text: str) -> None:
        match = re.match(r"^/start(?:\s+(.+))?$", text.strip(), re.IGNORECASE)
        code = ""
        if match:
            code = (match.group(1) or "").strip()
            if not code:
                await self._send(
                    peer_id,
                    f"Этот бот ещё не привязан к ПК. Ваш VK ID: {user_id}.\n"
                    "Откройте Dekstor → Настройки → Удалённое управление (VK), "
                    "скопируйте код привязки и отправьте сюда: /start КОД.",
                )
                return
        elif text.strip().casefold() in {"/id", "id", "мой id", "мой вк id"}:
            await self._send(
                peer_id,
                f"Ваш VK ID: {user_id}.\n"
                "Откройте Dekstor → Настройки → Удалённое управление (VK) и введите этот ID "
                "в поле «Разрешённый VK ID» (или отправьте /start КОД привязки).",
            )
            return
        else:
            code = text.strip()

        if self._pairing_rate_limited(user_id):
            await self._send(peer_id, "Слишком много попыток. Попробуйте через 10 минут.")
            return
        if code and self._check_pairing_code(code):
            await self._bind_user(user_id, peer_id)
            return
        attempts = self._bad_code_attempts.setdefault(user_id, [])
        attempts.append(time.time())
        await self._send(
            peer_id,
            f"Код не подошёл или истёк. Ваш VK ID: {user_id}.\n"
            "Возьмите новый код в Dekstor → Настройки → Удалённое управление (VK) "
            "и отправьте: /start КОД.",
        )

    # ------------------------------------------------------------------
    # Confirmation flow
    # ------------------------------------------------------------------
    def _confirmation_keyboard(self, nonce: str) -> dict[str, Any]:
        return {
            "inline": True,
            "buttons": [
                [
                    {
                        "action": {
                            "type": "callback",
                            "label": "Подтвердить",
                            "payload": json.dumps({"action": "confirm", "nonce": nonce}),
                        },
                        "color": "positive",
                    },
                    {
                        "action": {
                            "type": "callback",
                            "label": "Отмена",
                            "payload": json.dumps({"action": "cancel", "nonce": nonce}),
                        },
                        "color": "negative",
                    },
                ]
            ],
        }

    async def _request_confirmation(
        self, user_id: int, peer_id: int, title: str, text: str
    ) -> bool:
        if self._pending is not None:
            return False
        loop = asyncio.get_running_loop()
        self._loop = loop
        nonce = py_secrets.token_hex(8)
        future: asyncio.Future[bool] = loop.create_future()
        pending = _PendingConfirmation(
            nonce=nonce,
            user_id=int(user_id),
            peer_id=int(peer_id),
            future=future,
            expires_at=time.time() + self._confirm_timeout,
        )
        self._pending = pending
        prompt = (
            f"⚠ Требуется подтверждение\n{title}\n\n{text}\n\n"
            "Нажмите «Подтвердить» или «Отмена» под сообщением. "
            "Если кнопок нет — просто ответьте «да» или «отмена»."
        )
        await self._send(peer_id, prompt, keyboard=self._confirmation_keyboard(nonce))
        try:
            return await asyncio.wait_for(future, timeout=self._confirm_timeout)
        except asyncio.TimeoutError:
            await self._send(peer_id, "Время подтверждения истекло — действие отменено.")
            return False
        except asyncio.CancelledError:
            if not future.done():
                future.cancel()
            raise
        finally:
            if self._pending is pending:
                self._pending = None
            if not future.done():
                future.cancel()

    async def _handle_confirmation_text(self, text: str) -> bool:
        pending = self._pending
        if pending is None:
            return False
        norm = re.sub(r"[!.,\s]+", " ", text.strip().casefold()).strip()
        if norm in _CONFIRM_YES:
            self._resolve_pending(pending, True, pending.user_id)
            return True
        if norm in _CONFIRM_NO:
            self._resolve_pending(pending, False, pending.user_id)
            return True
        await self._send(
            pending.peer_id,
            "Сейчас ожидается подтверждение действия. Нажмите кнопку под сообщением "
            "или ответьте «да» / «отмена».",
        )
        return True

    def _resolve_pending(
        self,
        pending: _PendingConfirmation,
        approved: bool,
        user_id: int,
        nonce: str | None = None,
    ) -> bool:
        if self._pending is not pending:
            return False
        if int(user_id) != pending.user_id:
            return False
        if nonce is not None and not py_secrets.compare_digest(nonce, pending.nonce):
            return False
        if time.time() > pending.expires_at:
            return False
        if not pending.future.done():
            pending.future.set_result(bool(approved))
        return True

    # ------------------------------------------------------------------
    # Event handling
    # ------------------------------------------------------------------
    def _remember_message(self, message_id: int) -> bool:
        """Return False when this message was already handled."""
        if message_id <= 0:
            return True
        if message_id in self._seen_message_ids:
            return False
        self._seen_message_ids.append(message_id)
        if len(self._seen_message_ids) > 300:
            self._seen_message_ids = self._seen_message_ids[-200:]
        return True

    async def handle_update(self, update: dict[str, Any]) -> None:
        """Dispatch one Bots Long Poll update (public for tests/diagnostics)."""
        if not isinstance(update, dict):
            return
        kind = _text_of_event(update)
        obj = update.get("object")
        if not isinstance(obj, dict):
            return
        if kind == "message_new":
            await self._on_message_new(obj)
        elif kind == "message_event":
            await self._on_message_event(obj)
        elif kind == "message_deny":
            try:
                user_id = int(obj.get("user_id") or 0)
            except Exception:
                user_id = 0
            self._notify(f"VK remote: пользователь VK ID {user_id} запретил сообщения сообществу.", False)

    async def _on_message_new(self, obj: dict[str, Any]) -> None:
        message = obj.get("message") if isinstance(obj.get("message"), dict) else obj
        if not isinstance(message, dict):
            return
        try:
            from_id = int(message.get("from_id") or 0)
            peer_id = int(message.get("peer_id") or from_id)
            message_id = int(message.get("id") or message.get("conversation_message_id") or 0)
        except (TypeError, ValueError):
            return
        if from_id <= 0:
            return
        if not self._remember_message(message_id):
            return
        text = str(message.get("text") or "").strip()
        log.info(
            "VK remote: message_new from_id=%s peer_id=%s chars=%d",
            from_id, peer_id, len(text),
        )
        if peer_id != from_id:
            await self._send(
                peer_id,
                "Удалённое управление работает только в личном диалоге с сообществом.",
            )
            return
        allowed = self.allowed_user_id
        if not allowed:
            if not text and message.get("attachments"):
                await self._send(peer_id, "Отправьте код привязки текстом: /start КОД.")
                return
            await self._handle_pairing(from_id, peer_id, text)
            return
        if from_id != allowed:
            log.warning("VK remote: rejected message from unpaired VK user_id=%s", from_id)
            await self._send(peer_id, "Этот бот привязан к другому аккаунту.")
            return
        if text.strip().casefold() in {"/screenshot", "/скриншот", "/screen", "/скрин"}:
            text = "сделай скриншот"
        attachments_raw = message.get("attachments") or []
        if text and not attachments_raw and await self._handle_slash(from_id, peer_id, text):
            return
        if self._pending is not None and self._pending.user_id == from_id:
            await self._handle_confirmation_text(text)
            return
        if self._command_task is not None and not self._command_task.done():
            await self._send(peer_id, "Dekstor ещё выполняет предыдущую команду. Дождитесь ответа.")
            return
        if not text and not attachments_raw:
            return
        attachment_paths: list[Path] = []
        tempdir: Path | None = None
        if attachments_raw:
            attachment_paths, tempdir = await self._download_attachments(message, from_id)
            if not attachment_paths:
                await self._send(
                    peer_id,
                    "Не удалось принять вложение. Поддерживаются фото и документы "
                    "(до 25 МБ). Голосовые сообщения пока не поддерживаются — напишите текстом.",
                )
                return
        self._command_task = asyncio.create_task(
            self._run_command(
                from_id,
                peer_id,
                text,
                attachments=attachment_paths,
                cleanup_dir=tempdir,
            )
        )

    async def _download_attachments(
        self, message: dict[str, Any], message_id: int
    ) -> tuple[list[Path], Path | None]:
        """Download photos/documents from an incoming VK message to a temp dir."""
        raw = message.get("attachments") or []
        if not isinstance(raw, list) or not raw:
            return [], None
        tempdir = Path(tempfile.mkdtemp(prefix="dekstor-vk-"))
        paths: list[Path] = []
        for index, item in enumerate(raw[:5]):
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type") or "")
            url = ""
            ext = ""
            try:
                if kind == "photo":
                    photo = item.get("photo") or {}
                    sizes = photo.get("sizes") or []
                    best = max(
                        (s for s in sizes if isinstance(s, dict) and s.get("url")),
                        key=lambda s: int(s.get("width") or 0) * int(s.get("height") or 0),
                        default=None,
                    )
                    if best is not None:
                        url = str(best.get("url") or "")
                        ext = ".jpg"
                elif kind == "doc":
                    doc = item.get("doc") or {}
                    url = str(doc.get("url") or "")
                    raw_ext = str(doc.get("ext") or "bin").casefold().lstrip(".")
                    raw_ext = re.sub(r"[^a-z0-9]", "", raw_ext)[:8] or "bin"
                    ext = "." + raw_ext
                else:
                    continue
                if not url:
                    continue
                destination = tempdir / f"vk-{message_id}-{index}{ext}"
                await self._client.download(url, destination, max_bytes=_MAX_ATTACHMENT_BYTES)
                if destination.is_file() and destination.stat().st_size > 0:
                    paths.append(destination)
            except Exception as exc:
                log.warning("VK remote: attachment %s download failed: %s", kind, exc)
        if not paths:
            shutil.rmtree(tempdir, ignore_errors=True)
            return [], None
        return paths, tempdir

    async def _handle_slash(self, user_id: int, peer_id: int, text: str) -> bool:
        command = text.strip().split()[0].casefold() if text.strip() else ""
        if command == "/help":
            await self._send(peer_id, self._help_text())
            return True
        if command == "/id":
            await self._send(peer_id, f"Ваш VK ID: {user_id}.")
            return True
        if command == "/status":
            busy = self._command_task is not None and not self._command_task.done()
            pending = "ожидается подтверждение" if self._pending is not None else "нет"
            await self._send(
                peer_id,
                f"Dekstor VK remote активен.\n"
                f"Сообщество: {self._community_id()}.\n"
                f"Команда выполняется: {'да' if busy else 'нет'}.\n"
                f"Подтверждение: {pending}.\n"
                f"Ошибка: {self._last_error or 'нет'}.",
            )
            return True
        if command == "/cancel":
            pending = self._pending
            if pending is not None and pending.user_id == user_id:
                self._resolve_pending(pending, False, user_id)
                await self._send(peer_id, "Отмена подтверждения принята.")
            else:
                await self._send(peer_id, "Сейчас нет ожидающего подтверждения.")
            return True
        if command == "/start":
            await self._send(peer_id, "Этот аккаунт уже привязан к ПК. /help — список команд.")
            return True
        return False

    async def _on_message_event(self, obj: dict[str, Any]) -> None:
        try:
            user_id = int(obj.get("user_id") or 0)
            peer_id = int(obj.get("peer_id") or user_id)
        except (TypeError, ValueError):
            return
        allowed = self.allowed_user_id
        if not allowed or user_id != allowed:
            log.warning("VK remote: ignored callback from unpaired VK user_id=%s", user_id)
            return
        payload = obj.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = {}
        if not isinstance(payload, dict):
            payload = {}
        event_id = str(obj.get("event_id") or "")
        action = str(payload.get("action") or "")
        nonce = str(payload.get("nonce") or "")
        pending = self._pending
        if pending is not None and action in {"confirm", "cancel"}:
            if self._resolve_pending(pending, action == "confirm", user_id, nonce):
                ack = "Подтверждено" if action == "confirm" else "Отменено"
            else:
                ack = "Запрос устарел или уже обработан"
        else:
            ack = "Запрос устарел"
        if event_id and self._client is not None:
            try:
                await self._client.answer_callback(event_id, user_id, peer_id, ack)
            except Exception as exc:
                log.debug("VK remote: answer_callback failed: %s", exc)

    async def _run_command(
        self,
        user_id: int,
        peer_id: int,
        text: str,
        *,
        attachments: list[Path] | None = None,
        cleanup_dir: Path | None = None,
    ) -> None:
        try:
            reply = await self._on_command(
                RemoteCommand(text=text, attachments=list(attachments or [])),
                lambda title, prompt: self._request_confirmation(user_id, peer_id, title, prompt),
            )
            if isinstance(reply, RemoteReply):
                reply_text = reply.text
                reply_attachments = list(reply.attachments)
            else:
                reply_text = str(reply or "")
                reply_attachments = []
            await self._send(peer_id, reply_text, attachments=reply_attachments)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("VK remote: command handler failed")
            await self._send(peer_id, f"Ошибка выполнения команды: {exc}")
        finally:
            if cleanup_dir is not None:
                shutil.rmtree(cleanup_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Long Poll loop
    # ------------------------------------------------------------------
    def _community_id(self) -> int:
        try:
            return int(self._config_provider().remote.vk_community_id or 0)
        except Exception:
            return 0

    def _api_version(self) -> str:
        try:
            return str(self._config_provider().remote.vk_api_version or DEFAULT_API_VERSION)
        except Exception:
            return DEFAULT_API_VERSION

    async def run(self) -> None:
        if not self._token:
            self._notify("VK remote: токен бота не задан.", False)
            return
        community_id = self._community_id()
        if community_id <= 0:
            self._notify("VK remote: не указан ID сообщества VK.", False)
            return
        self._loop = asyncio.get_running_loop()
        client = self._client
        if client is None:
            client = VKClient(self._token, self._api_version())
            self._client = client
        server = key = ts = ""
        backoff = 1.0
        notice_started = False
        try:
            while not self._stop.is_set():
                try:
                    if not server:
                        server, key, ts = await client.get_long_poll_server(community_id)
                        self._connected = True
                        self._last_error = ""
                        if not notice_started:
                            self._notify("VK remote подключён (Long Poll).", True)
                            notice_started = True
                        backoff = 1.0
                    payload = await client.poll(server, key, ts, wait=self._poll_wait)
                    failed = payload.get("failed")
                    if failed:
                        failed_code = int(failed)
                        if failed_code == 1 and payload.get("ts"):
                            ts = str(payload["ts"])
                            continue
                        server = key = ts = ""
                        await asyncio.sleep(0.5)
                        continue
                    ts = str(payload.get("ts") or ts)
                    updates = payload.get("updates") or []
                    for update in updates:
                        try:
                            await self.handle_update(update)
                        except Exception:
                            log.exception("VK remote: update handling failed")
                except asyncio.CancelledError:
                    raise
                except VKApiError as exc:
                    self._last_error = str(exc)
                    if exc.code in _FATAL_API_CODES:
                        self._notify(
                            f"VK remote: ошибка VK API {exc.code}: {exc.message}. "
                            "Проверьте токен, ID сообщества и права бота.",
                            False,
                        )
                        break
                    now = time.time()
                    if now - self._last_notice > 60:
                        self._notify(f"VK remote: связь с VK недоступна ({exc.message}). Повторяю…", False)
                        self._last_notice = now
                    server = key = ts = ""
                    await asyncio.sleep(backoff)
                    backoff = min(30.0, backoff * 1.7)
                except Exception as exc:
                    self._last_error = str(exc)
                    log.exception("VK remote: Long Poll loop error")
                    now = time.time()
                    if now - self._last_notice > 60:
                        self._notify(f"VK remote: ошибка связи: {exc}. Повторяю…", False)
                        self._last_notice = now
                    server = key = ts = ""
                    await asyncio.sleep(backoff)
                    backoff = min(30.0, backoff * 1.7)
        except asyncio.CancelledError:
            log.info("VK remote: Long Poll stopped")
            raise
        finally:
            self._connected = False
            task = self._command_task
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
            pending = self._pending
            if pending is not None and not pending.future.done():
                pending.future.cancel()
            self._pending = None
            if self._owns_client and client is not None:
                try:
                    await client.aclose()
                except Exception:
                    pass
