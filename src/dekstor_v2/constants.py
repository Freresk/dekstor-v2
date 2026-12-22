"""Application-wide constants and Windows data locations."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import __version__

APP_NAME = "Dekstor 2.2 Test"
APP_SHORT_NAME = "Dekstor 2.2"
# Internal IDs stay DekstorV3Test for compatibility with the existing test
# install: config, journal, keyring entry and single-instance mutex keep working.
APP_ID = "DekstorV3Test"
VERSION = __version__
ORGANIZATION = "Dekstor"
MUTEX_NAME = r"Local\DekstorV3Test.SingleInstance"
KEYRING_SERVICE = "DekstorV3Test"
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


def _portable_data_dir() -> Path | None:
    """V3 Test alpha: a portable.flag beside the frozen exe keeps data inside
    the test installation folder, isolated from both 2.13.0 and the user's
    normal AppData.  Source runs are unaffected (no frozen exe)."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        exe_dir = Path(sys.executable).resolve().parent
    except OSError:
        return None
    if (exe_dir / "portable.flag").is_file():
        return exe_dir / "data"
    return None


def data_dir() -> Path:
    """Return the writable per-user data directory (%APPDATA%\\DekstorV2)."""
    override = _env_path("DEKSTOR_DATA_DIR")
    if override is not None:
        return override
    portable = _portable_data_dir()
    if portable is not None:
        return portable
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / APP_ID
    return Path.home() / ".dekstor" / APP_ID


def logs_dir() -> Path:
    override = _env_path("DEKSTOR_LOG_DIR")
    if override is not None:
        return override
    if _portable_data_dir() is not None:
        return data_dir() / "logs"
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
    if _portable_data_dir() is not None:
        return data_dir() / "cache"
    if os.environ.get("DEKSTOR_DATA_DIR"):
        return data_dir() / "cache"
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) / APP_ID / "cache") if base else data_dir() / "cache"


def pictures_dir() -> Path:
    override = _env_path("DEKSTOR_PICTURES_DIR")
    if override is not None:
        return override
    if _portable_data_dir() is not None:
        return data_dir() / "screenshots"
    if os.environ.get("DEKSTOR_DATA_DIR"):
        return data_dir() / "screenshots"
    base = os.environ.get("USERPROFILE")
    return (Path(base) / "Pictures" / "DekstorV3Test") if base else data_dir() / "screenshots"


def ensure_runtime_dirs() -> None:
    for path in (data_dir(), logs_dir(), cache_dir(), voice_models_dir(), pictures_dir()):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            # Screenshots/cache may live in a protected shell folder; the app
            # still starts and reports the specific failure when used.
            if path in {data_dir(), logs_dir()}:
                raise
