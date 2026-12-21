"""Configuration, Windows autostart and secret storage."""

from .autostart import AutostartManager
from .config import AppConfig, ConfigStore
from .secrets import MemorySecretStore, SecretStore, SecretStorageError

__all__ = [
    "AppConfig",
    "AutostartManager",
    "ConfigStore",
    "MemorySecretStore",
    "SecretStore",
    "SecretStorageError",
]
