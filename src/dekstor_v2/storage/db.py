"""Thread-safe SQLite database with schema migrations and repositories."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.models import actions_to_payload
from ..settings.config import config_path
from .defaults import DEFAULT_SCENARIOS, DEFAULT_SITES

log = logging.getLogger(__name__)

SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    trigger_type TEXT NOT NULL DEFAULT 'phrase',
    trigger_value TEXT NOT NULL DEFAULT '',
    actions_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    trigger_json TEXT NOT NULL DEFAULT '{}',
    steps_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS apps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    path TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    working_dir TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    url TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    search_url TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    session_id TEXT NOT NULL DEFAULT 'default'
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_session ON chat_history(session_id, id);
CREATE INDEX IF NOT EXISTS idx_logs_created ON logs(created_at);
CREATE INDEX IF NOT EXISTS idx_commands_enabled ON commands(enabled);
CREATE INDEX IF NOT EXISTS idx_scenarios_enabled ON scenarios(enabled);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path and str(path) != ":memory:" else path or config_path().with_name(
            "dekstor.db"
        )
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def connect(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                target = str(self.path)
                if target != ":memory:":
                    Path(target).parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(
                    target,
                    timeout=15,
                    check_same_thread=False,
                )
                self._conn.row_factory = sqlite3.Row
                self._conn.execute("PRAGMA foreign_keys = ON")
                self._conn.execute("PRAGMA busy_timeout = 5000")
                if target != ":memory:":
                    self._conn.execute("PRAGMA journal_mode = WAL")
                    self._conn.execute("PRAGMA synchronous = NORMAL")
                self._migrate()
            return self._conn

    def _migrate(self) -> None:
        assert self._conn is not None
        current = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"База данных создана более новой версией Dekstor (schema {current}). "
                "Обновите приложение."
            )
        if current < 1:
            with self._conn:
                self._conn.executescript(SCHEMA)
                self._seed_defaults()
            log.info("База данных инициализирована: %s", self.path)
            current = 1
        if current < 2:
            # Add the Yandex Music shortcut to databases created before 2.0.1.
            yandex_music = next(site for site in DEFAULT_SITES if site["name"] == "Яндекс Музыка")
            with self._conn:
                self._ensure_site(yandex_music)
                self._conn.execute("PRAGMA user_version = 2")
            log.info("База данных обновлена до schema 2: добавлена Яндекс Музыка")
            current = 2
        if current < 3:
            deepseek = next(site for site in DEFAULT_SITES if site["name"] == "DeepSeek")
            with self._conn:
                self._ensure_site(deepseek)
                self._conn.execute("PRAGMA user_version = 3")
            log.info("База данных обновлена до schema 3: добавлен DeepSeek")

    def _ensure_site(self, site: dict[str, object]) -> None:
        assert self._conn is not None
        exists = self._conn.execute("SELECT 1 FROM sites WHERE name = ?", (site["name"],)).fetchone()
        if not exists:
            self._conn.execute(
                "INSERT INTO sites(name, url, aliases_json, search_url) VALUES (?, ?, ?, ?)",
                (
                    site["name"],
                    site["url"],
                    json.dumps(site["aliases"], ensure_ascii=False),
                    site.get("search_url", ""),
                ),
            )

    def _seed_defaults(self) -> None:
        assert self._conn is not None
        site_count = int(self._conn.execute("SELECT COUNT(*) FROM sites").fetchone()[0])
        if site_count == 0:
            for site in DEFAULT_SITES:
                self._ensure_site(site)
        scenario_count = int(self._conn.execute("SELECT COUNT(*) FROM scenarios").fetchone()[0])
        if scenario_count == 0:
            for scenario in DEFAULT_SCENARIOS:
                self._conn.execute(
                    "INSERT INTO scenarios(name, description, trigger_json, steps_json, enabled, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        scenario["name"],
                        scenario.get("description", ""),
                        json.dumps(scenario["trigger"], ensure_ascii=False),
                        json.dumps(scenario["steps"], ensure_ascii=False),
                        int(bool(scenario.get("enabled", False))),
                        _now_iso(),
                    ),
                )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        with self._lock:
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> sqlite3.Cursor:
        conn = self.connect()
        with self._lock:
            return conn.execute(sql, params)

    def executemany(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        conn = self.connect()
        with self._lock, conn:
            conn.executemany(sql, rows)

    def fetchone(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            cursor = self.execute(sql, params)
            return cursor.fetchone()

    def fetchall(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            cursor = self.execute(sql, params)
            return cursor.fetchall()

    def scalar(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        row = self.fetchone(sql, params)
        return row[0] if row is not None else None

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


def _loads(raw: str, fallback: Any) -> Any:
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


class DataStore:
    """Facade that owns the database and all repositories."""

    def __init__(self, database: Database | None = None) -> None:
        from .repositories import (
            AppRepository,
            ChatRepository,
            CommandRepository,
            LogRepository,
            ScenarioRepository,
            SettingsRepository,
            SiteRepository,
        )

        self.database = database or Database()
        self.database.connect()
        self.commands = CommandRepository(self.database)
        self.scenarios = ScenarioRepository(self.database)
        self.apps = AppRepository(self.database)
        self.sites = SiteRepository(self.database)
        self.chat = ChatRepository(self.database)
        self.settings = SettingsRepository(self.database)
        self.logs = LogRepository(self.database)

    def close(self) -> None:
        self.database.close()


__all__ = ["DataStore", "Database", "SCHEMA_VERSION", "actions_to_payload", "_loads", "_now_iso"]
