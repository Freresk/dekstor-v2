"""API-key storage. On Windows keyring uses the Credential Locker."""

from __future__ import annotations

import logging
import os
from typing import Protocol

from ..constants import KEYRING_API_KEY, KEYRING_SERVICE

log = logging.getLogger(__name__)


class SecretStorageError(RuntimeError):
    pass


class SecretStoreProtocol(Protocol):
    def get_api_key(self) -> str | None: ...
    def set_api_key(self, value: str) -> None: ...
    def delete_api_key(self) -> None: ...


class SecretStore:
    """Thin keyring wrapper with an explicit development-only env fallback."""

    def __init__(self, service: str = KEYRING_SERVICE, account: str = KEYRING_API_KEY) -> None:
        self.service = service
        self.account = account
        self._keyring = None
        self._unavailable_reason = ""

    def _load(self):
        if self._keyring is not None:
            return self._keyring
        try:
            import keyring

            backend = keyring.get_keyring()
            backend_name = type(backend).__name__
            if "fail" in backend_name.lower():
                raise RuntimeError(f"keyring backend: {backend_name}")
            self._keyring = keyring
            return keyring
        except Exception as exc:  # pragma: no cover - backend specific
            self._unavailable_reason = str(exc)
            log.warning("Windows Credential Manager недоступен: %s", exc)
            raise SecretStorageError(
                "Хранилище Windows Credential Manager недоступно. "
                "Установите keyring с поддержкой Windows или задайте ключ через переменную DEEPSEEK_API_KEY."
            ) from exc

    def get_api_key(self) -> str | None:
        env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if env_key:
            return env_key
        try:
            keyring = self._load()
            return keyring.get_password(self.service, self.account)
        except SecretStorageError:
            return None
        except Exception as exc:
            log.warning("Не удалось прочитать ключ API: %s", exc)
            return None

    def set_api_key(self, value: str) -> None:
        value = value.strip()
        if not value:
            self.delete_api_key()
            return
        keyring = self._load()
        keyring.set_password(self.service, self.account, value)

    def delete_api_key(self) -> None:
        try:
            keyring = self._load()
            keyring.delete_password(self.service, self.account)
        except Exception as exc:
            log.debug("Ключ API не удалён/не найден: %s", exc)

    # Generic named secrets for connectors.  They live in the same Windows
    # Credential Locker service, but under separate account names.
    def get_secret(self, name: str) -> str | None:
        if not name:
            return None
        if name == self.account:
            return self.get_api_key()
        try:
            keyring = self._load()
            return keyring.get_password(self.service, name)
        except SecretStorageError:
            return None
        except Exception as exc:
            log.warning("Не удалось прочитать секрет %s: %s", name, exc)
            return None

    def set_secret(self, name: str, value: str) -> None:
        if not name:
            raise ValueError("Не указано имя секрета")
        if name == self.account:
            self.set_api_key(value)
            return
        value = value.strip()
        if not value:
            self.delete_secret(name)
            return
        keyring = self._load()
        keyring.set_password(self.service, name, value)

    def delete_secret(self, name: str) -> None:
        if not name:
            return
        if name == self.account:
            self.delete_api_key()
            return
        try:
            keyring = self._load()
            keyring.delete_password(self.service, name)
        except Exception as exc:
            log.debug("Секрет %s не удалён/не найден: %s", name, exc)

    @property
    def available(self) -> bool:
        try:
            self._load()
            return True
        except SecretStorageError:
            return False


class MemorySecretStore:
    """Test double; never used by the production application."""

    def __init__(self, value: str | None = None) -> None:
        self._value = value
        self._secrets: dict[str, str] = {}

    def get_api_key(self) -> str | None:
        return self._value

    def set_api_key(self, value: str) -> None:
        self._value = value.strip() or None

    def delete_api_key(self) -> None:
        self._value = None

    def get_secret(self, name: str) -> str | None:
        return self._secrets.get(name)

    def set_secret(self, name: str, value: str) -> None:
        if value.strip():
            self._secrets[name] = value.strip()
        else:
            self._secrets.pop(name, None)

    def delete_secret(self, name: str) -> None:
        self._secrets.pop(name, None)
