"""JSON configuration with Pydantic validation and atomic persistence."""

from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..constants import (
    DEFAULT_HOTKEY_PTT,
    DEFAULT_HOTKEY_WINDOW,
    DEFAULT_SYSTEM_PROMPT,
    config_path,
)

log = logging.getLogger(__name__)


class _Section(BaseModel):
    model_config = ConfigDict(extra="allow")


class GeneralConfig(_Section):
    theme: Literal["dark", "light", "system"] = "dark"
    language: Literal["ru", "en"] = "ru"
    accent_color: str = "#31d6ff"
    autostart: bool = False
    start_minimized: bool = False
    minimize_to_tray: bool = True
    close_to_tray: bool = True
    animations: bool = True
    confirm_dangerous: bool = True
    quick_actions: list[str] = Field(
        default_factory=lambda: [
            "builtin:youtube",
            "builtin:search",
            "builtin:quieter",
            "builtin:screenshot",
            "builtin:help",
            "builtin:new_chat",
        ]
    )
    hotkey_ptt: str = DEFAULT_HOTKEY_PTT
    hotkey_command: str = "ctrl+alt+c"
    hotkey_window: str = DEFAULT_HOTKEY_WINDOW
    hotkey_voice_toggle: str = "ctrl+alt+m"
    show_tray_notifications: bool = True
    check_updates: bool = True

    @field_validator("accent_color")
    @classmethod
    def _valid_hex(cls, value: str) -> str:
        value = value.strip()
        if len(value) != 7 or not value.startswith("#"):
            raise ValueError("Цвет должен быть в формате #RRGGBB")
        int(value[1:], 16)
        return value.lower()


class VoiceConfig(_Section):
    input_device: str = ""
    input_sensitivity: float = 0.55
    wake_word_enabled: bool = False
    wake_words: list[str] = Field(
        default_factory=lambda: [
            "декстор",
            "декстер",
            "декстера",
            "декстар",
            "декстыр",
            "декстир",
            "дек",
            "дек стор",
            "дэкстор",
            "дэкстер",
            "дэкстера",
            "дэкстар",
            "дэкстыр",
        ]
    )
    wake_word_silence_seconds: float = 1.1
    stt_model_path: str = ""
    tts_enabled: bool = True
    tts_engine: Literal["silero", "edge", "sapi5", "piper"] = "piper"
    piper_exe: str = ""
    piper_model: str = ""
    auto_gain: bool = True
    tts_gender: Literal["female", "male", "auto"] = "male"
    tts_voice: str = ""
    tts_rate: int = 0
    tts_volume: float = 1.0
    tts_pitch: int = 0
    speak_ai_replies: bool = False
    speak_confirmations: bool = True
    barge_in_enabled: bool = False
    custom_phrases: dict[str, str] = Field(default_factory=dict)

    @field_validator("wake_words")
    @classmethod
    def _normalize_wake_words(cls, words: list[str]) -> list[str]:
        cleaned: list[str] = []
        for word in words:
            word = word.strip().lower()
            if word and word not in cleaned:
                cleaned.append(word)
        return cleaned or ["декстор", "декстер"]

    @field_validator("input_sensitivity", "tts_volume")
    @classmethod
    def _clamp(cls, value: float) -> float:
        return max(0.0, min(1.0, float(value)))


class AIConfig(_Section):
    provider: Literal["deepseek", "ollama"] = "deepseek"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_vision_model: str = "qwen2.5vl:7b"
    fallback_to_deepseek: bool = True
    allow_cloud_vision: bool = False
    computer_control_enabled: bool = False
    model: Literal["deepseek-chat", "deepseek-reasoner", "deepseek-flash"] = "deepseek-chat"
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    context_messages: int = Field(default=20, ge=2, le=100)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    api_base: str = "https://api.deepseek.com"
    timeout_seconds: float = Field(default=30.0, ge=5.0, le=120.0)
    stream: bool = True
    enable_scenario_tools: bool = False


class IntegrationsConfig(_Section):
    default_browser: str = ""
    obs_host: str = "127.0.0.1"
    obs_port: int = 4455
    obs_password: str = ""
    app_paths: dict[str, str] = Field(default_factory=dict)
    discord_mute_hotkey: str = "ctrl+shift+m"
    discord_deafen_hotkey: str = "ctrl+shift+d"
    yandex_music_play_hotkey: str = "media_play_pause"
    close_app_after_command: bool = False


class EmailAccountConfig(_Section):
    id: str = ""
    label: str = ""
    email: str = ""
    imap_host: str = "imap.yandex.ru"
    imap_port: int = Field(default=993, ge=1, le=65535)
    username: str = ""
    enabled: bool = True


class ConnectorsConfig(_Section):
    news_enabled: bool = True
    news_feeds: list[str] = Field(
        default_factory=lambda: [
            "https://ria.ru/export/rss2/archive/index.xml",
            "https://tass.ru/rss/v2.xml",
            "https://lenta.ru/rss/news",
            "https://habr.com/ru/rss/news/?fl=ru",
        ]
    )
    news_limit: int = Field(default=5, ge=1, le=20)
    weather_enabled: bool = True
    weather_city: str = ""
    weather_lat: float | None = None
    weather_lon: float | None = None
    email_enabled: bool = False
    email_accounts: list[EmailAccountConfig] = Field(default_factory=list)
    email_limit: int = Field(default=5, ge=1, le=20)
    email_days: int = Field(default=1, ge=1, le=14)
    email_unread_only: bool = True
    steam_enabled: bool = False
    steam_id: str = ""
    steam_limit: int = Field(default=3, ge=1, le=10)
    steam_deals_enabled: bool = True
    steam_deals_limit: int = Field(default=5, ge=1, le=50)
    digest_on_start: bool = False
    last_digest_date: str = ""


class RemoteConfig(_Section):
    """VK remote control.  The bot token is kept in Windows Credential Manager,
    never in this JSON file."""

    enabled: bool = False
    vk_community_id: int = Field(default=0, ge=0)
    vk_allowed_user_id: int = Field(default=0, ge=0)
    vk_api_version: str = "5.199"
    confirm_dangerous: bool = True


class OperatorConfig(_Section):
    """Dekstor V3 experimental AI operator settings.

    provider controls the single model that owns the whole operator loop.
    Pure deepseek/local modes never silently call the other provider.
    """

    enabled: bool = True
    provider: Literal["deepseek", "local", "hybrid"] = "deepseek"
    mode: Literal["manage", "recommend", "dry_run", "guide"] = "manage"
    # Capture only the active window for the Agent (private mode): other
    # windows/chats/files are never included in screenshots sent to the model.
    private_capture: bool = False
    web_engine: Literal["google", "yandex"] = "google"
    max_steps: int = Field(default=6, ge=1, le=16)
    max_seconds: float = Field(default=90.0, ge=10.0, le=300.0)
    # Skydive-style "Агент" mode: action pace, custom instructions and limits.
    agent_default: bool = True
    agent_action_speed: Literal["deliberate", "balanced", "fast"] = "balanced"
    # Optional short text advice from the local Ollama model (no screenshots).
    agent_local_helper: bool = False
    agent_custom_instructions: str = ""
    agent_max_steps: int = Field(default=16, ge=1, le=20)
    agent_max_seconds: float = Field(default=240.0, ge=30.0, le=300.0)
    browser_profile: str = ""
    discord_mute_hotkey: str = "ctrl+shift+m"
    discord_deafen_hotkey: str = "ctrl+shift+d"
    tanks_app_names: list[str] = Field(
        default_factory=lambda: ["мир танков", "танки", "lesta game center", "tanki"]
    )
    tanks_play_labels: list[str] = Field(
        default_factory=lambda: ["играть", "в бой", "play", "запустить"]
    )


class PrivacyConfig(_Section):
    store_chat_history: bool = True
    store_action_logs: bool = True
    telemetry_enabled: bool = False


class AdvancedConfig(_Section):
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_retention_mb: int = Field(default=50, ge=5, le=500)
    max_http_response_kb: int = 512
    update_channel: Literal["stable", "beta"] = "stable"


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: int = 1
    general: GeneralConfig = Field(default_factory=GeneralConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    integrations: IntegrationsConfig = Field(default_factory=IntegrationsConfig)
    connectors: ConnectorsConfig = Field(default_factory=ConnectorsConfig)
    remote: RemoteConfig = Field(default_factory=RemoteConfig)
    operator: OperatorConfig = Field(default_factory=OperatorConfig)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)
    advanced: AdvancedConfig = Field(default_factory=AdvancedConfig)

    def merged_with(self, values: dict[str, Any]) -> "AppConfig":
        current = self.model_dump(mode="python")
        _deep_merge(current, values)
        return AppConfig.model_validate(current)


def _deep_merge(base: dict[str, Any], incoming: dict[str, Any]) -> None:
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


class ConfigStore:
    """Loads/saves ``%APPDATA%\\DekstorV2\\config.json`` atomically."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_path()
        self._config: AppConfig | None = None

    @property
    def config(self) -> AppConfig:
        if self._config is None:
            self._config = self.load()
        return self._config

    def load(self) -> AppConfig:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            config = AppConfig()
            self._config = config
            self.save(config)
            return config
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("корень конфигурации должен быть объектом")
            config = AppConfig.model_validate(raw)
        except (OSError, ValueError, ValidationError, json.JSONDecodeError) as exc:
            log.error("Повреждён config.json: %s", exc)
            backup = self.path.with_suffix(
                f".bad-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.json"
            )
            try:
                shutil.copy2(self.path, backup)
            except OSError:
                pass
            config = AppConfig()
            self._config = config
            self.save(config)
            return config
        self._config = config
        return config

    def save(self, config: AppConfig | None = None) -> AppConfig:
        config = config or self.config
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = config.model_dump(mode="json")
        payload["version"] = 1
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        # A fixed sibling temp file avoids platform-specific mkstemp ACLs and
        # still gives atomic replace semantics on NTFS.
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        finally:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass
        self._config = config
        return config

    def update(self, values: dict[str, Any]) -> AppConfig:
        config = self.config.merged_with(values)
        return self.save(config)

    def reset(self) -> AppConfig:
        return self.save(AppConfig())

    def export_to(self, path: Path, include_secrets: bool = False) -> None:
        # Secrets are deliberately never written to an exported config.
        del include_secrets
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.config.model_dump(mode="json")
        payload["_exported_at"] = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def import_from(self, path: Path) -> AppConfig:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Некорректный файл настроек")
        raw.pop("_exported_at", None)
        config = AppConfig.model_validate(raw)
        return self.save(config)
