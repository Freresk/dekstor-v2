"""Application-wide constants and Windows data locations."""

from __future__ import annotations

import os
from pathlib import Path

from . import __version__

APP_NAME = "Dekstor V2"
APP_SHORT_NAME = "Dekstor"
APP_ID = "DekstorV2"
VERSION = __version__
ORGANIZATION = "Dekstor"
MUTEX_NAME = r"Local\DekstorV2.SingleInstance.v2"
KEYRING_SERVICE = "DekstorV2"
KEYRING_API_KEY = "deepseek-api-key"
KEYRING_REMOTE_VK_TOKEN = "remote-vk-token"
DEFAULT_API_BASE = "https://api.deepseek.com"
DEEPSEEK_MODELS = ("deepseek-chat", "deepseek-reasoner", "deepseek-flash")
DEFAULT_SYSTEM_PROMPT = "Ты — Dekstor, помощник пользователя Windows. Отвечай кратко на русском."
GITHUB_RELEASES_URL = "https://github.com/Freresk/dekstor-v2/releases"
PROJECT_URL = "https://github.com/Freresk/dekstor-v2"
DEFAULT_HOTKEY_PTT = "ctrl+alt+d"
DEFAULT_HOTKEY_WINDOW = "ctrl+alt+space"


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    return Path(value).expanduser().resolve() if value else None


def data_dir() -> Path:
    """Return the writable per-user data directory (%APPDATA%\\DekstorV2)."""
    override = _env_path("DEKSTOR_DATA_DIR")
    if override is not None:
        return override
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / APP_ID
    return Path.home() / ".dekstor" / APP_ID


def logs_dir() -> Path:
    override = _env_path("DEKSTOR_LOG_DIR")
    if override is not None:
        return override
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / APP_ID / "logs"
    return data_dir() / "logs"


def config_path() -> Path:
    return data_dir() / "config.json"


def database_path() -> Path:
    return data_dir() / "dekstor.db"


def voice_models_dir() -> Path:
    return data_dir() / "models"


def cache_dir() -> Path:
    override = _env_path("DEKSTOR_CACHE_DIR")
    if override is not None:
        return override
    if os.environ.get("DEKSTOR_DATA_DIR"):
        return data_dir() / "cache"
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) / APP_ID / "cache") if base else data_dir() / "cache"


def pictures_dir() -> Path:
    override = _env_path("DEKSTOR_PICTURES_DIR")
    if override is not None:
        return override
    if os.environ.get("DEKSTOR_DATA_DIR"):
        return data_dir() / "screenshots"
    base = os.environ.get("USERPROFILE")
    return (Path(base) / "Pictures" / "Dekstor") if base else data_dir() / "screenshots"


def ensure_runtime_dirs() -> None:
    for path in (data_dir(), logs_dir(), cache_dir(), voice_models_dir(), pictures_dir()):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            # Screenshots/cache may live in a protected shell folder; the app
            # still starts and reports the specific failure when used.
            if path in {data_dir(), logs_dir()}:
                raise
