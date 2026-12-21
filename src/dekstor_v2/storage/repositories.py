"""CRUD repositories for commands, scenarios, apps, sites, chat and settings."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any

from ..core.models import (
    ActionSpec,
    AppEntry,
    ChatMessage,
    Scenario,
    SiteEntry,
    TriggerSpec,
    TriggerType,
    UserCommand,
    actions_to_payload,
    parse_actions_payload,
)
from .db import Database, _loads, _now_iso

log = logging.getLogger(__name__)


def _parse_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _row_value(row: sqlite3.Row, key: str, default: Any = "") -> Any:
    try:
        value = row[key]
        return default if value is None else value
    except (IndexError, KeyError):
        return default


class CommandRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def _to_model(self, row: sqlite3.Row) -> UserCommand:
        try:
            actions = parse_actions_payload(_loads(row["actions_json"], []))
        except ValueError as exc:
            log.warning("Команда %s содержит некорректные действия: %s", row["id"], exc)
            actions = []
        try:
            trigger_type = TriggerType(row["trigger_type"])
        except ValueError:
            trigger_type = TriggerType.PHRASE
        return UserCommand(
            id=int(row["id"]),
            name=row["name"],
            trigger_type=trigger_type,
            trigger_value=_row_value(row, "trigger_value"),
            actions=actions,
            enabled=bool(row["enabled"]),
            created_at=_parse_datetime(_row_value(row, "created_at")),
        )

    def list(self, enabled_only: bool = False) -> list[UserCommand]:
        sql = "SELECT * FROM commands"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY id ASC"
        return [self._to_model(row) for row in self.db.fetchall(sql)]

    def get(self, command_id: int) -> UserCommand | None:
        row = self.db.fetchone("SELECT * FROM commands WHERE id = ?", (command_id,))
        return self._to_model(row) if row else None

    def find_by_name(self, name: str) -> UserCommand | None:
        normalized = name.strip().casefold()
        for command in self.list():
            if command.name.strip().casefold() == normalized or command.trigger_value.strip().casefold() == normalized:
                return command
        return None

    def create(self, command: UserCommand) -> UserCommand:
        created_at = command.created_at or datetime.now(timezone.utc)
        cursor = self.db.execute(
            "INSERT INTO commands(name, trigger_type, trigger_value, actions_json, enabled, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                command.name,
                command.trigger_type.value,
                command.trigger_value,
                json.dumps(actions_to_payload(command.actions), ensure_ascii=False),
                int(command.enabled),
                created_at.isoformat(),
            ),
        )
        self.db.connect().commit()
        command.id = int(cursor.lastrowid)
        command.created_at = created_at
        return command

    def update(self, command: UserCommand) -> UserCommand:
        if command.id is None:
            raise ValueError("У команды нет id")
        self.db.execute(
            "UPDATE commands SET name=?, trigger_type=?, trigger_value=?, actions_json=?, enabled=? WHERE id=?",
            (
                command.name,
                command.trigger_type.value,
                command.trigger_value,
                json.dumps(actions_to_payload(command.actions), ensure_ascii=False),
                int(command.enabled),
                command.id,
            ),
        )
        self.db.connect().commit()
        return command

    def save(self, command: UserCommand) -> UserCommand:
        return self.update(command) if command.id is not None else self.create(command)

    def delete(self, command_id: int) -> bool:
        cursor = self.db.execute("DELETE FROM commands WHERE id = ?", (command_id,))
        self.db.connect().commit()
        return cursor.rowcount > 0

    def set_enabled(self, command_id: int, enabled: bool) -> None:
        self.db.execute("UPDATE commands SET enabled=? WHERE id=?", (int(enabled), command_id))
        self.db.connect().commit()


class ScenarioRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def _to_model(self, row: sqlite3.Row) -> Scenario:
        trigger_raw = _loads(row["trigger_json"], {})
        if not isinstance(trigger_raw, dict):
            trigger_raw = {}
        try:
            trigger = TriggerSpec.model_validate(trigger_raw)
        except Exception:
            trigger = TriggerSpec()
        try:
            steps = parse_actions_payload(_loads(row["steps_json"], []))
        except ValueError as exc:
            log.warning("Сценарий %s содержит некорректные шаги: %s", row["id"], exc)
            steps = []
        return Scenario(
            id=int(row["id"]),
            name=row["name"],
            description=_row_value(row, "description"),
            trigger=trigger,
            steps=steps,
            enabled=bool(row["enabled"]),
            created_at=_parse_datetime(_row_value(row, "created_at")),
        )

    def list(self, enabled_only: bool = False) -> list[Scenario]:
        sql = "SELECT * FROM scenarios"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY id ASC"
        return [self._to_model(row) for row in self.db.fetchall(sql)]

    def get(self, scenario_id: int) -> Scenario | None:
        row = self.db.fetchone("SELECT * FROM scenarios WHERE id = ?", (scenario_id,))
        return self._to_model(row) if row else None

    def find_by_name(self, name: str) -> Scenario | None:
        normalized = name.strip().casefold()
        for scenario in self.list():
            if scenario.name.strip().casefold() == normalized:
                return scenario
            if scenario.trigger.value.strip().casefold() == normalized:
                return scenario
        return None

    def create(self, scenario: Scenario) -> Scenario:
        created_at = scenario.created_at or datetime.now(timezone.utc)
        cursor = self.db.execute(
            "INSERT INTO scenarios(name, description, trigger_json, steps_json, enabled, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                scenario.name,
                scenario.description,
                json.dumps(scenario.trigger.model_dump(mode="json"), ensure_ascii=False),
                json.dumps(actions_to_payload(scenario.steps), ensure_ascii=False),
                int(scenario.enabled),
                created_at.isoformat(),
            ),
        )
        self.db.connect().commit()
        scenario.id = int(cursor.lastrowid)
        scenario.created_at = created_at
        return scenario

    def update(self, scenario: Scenario) -> Scenario:
        if scenario.id is None:
            raise ValueError("У сценария нет id")
        self.db.execute(
            "UPDATE scenarios SET name=?, description=?, trigger_json=?, steps_json=?, enabled=? WHERE id=?",
            (
                scenario.name,
                scenario.description,
                json.dumps(scenario.trigger.model_dump(mode="json"), ensure_ascii=False),
                json.dumps(actions_to_payload(scenario.steps), ensure_ascii=False),
                int(scenario.enabled),
                scenario.id,
            ),
        )
        self.db.connect().commit()
        return scenario

    def save(self, scenario: Scenario) -> Scenario:
        return self.update(scenario) if scenario.id is not None else self.create(scenario)

    def delete(self, scenario_id: int) -> bool:
        cursor = self.db.execute("DELETE FROM scenarios WHERE id = ?", (scenario_id,))
        self.db.connect().commit()
        return cursor.rowcount > 0

    def set_enabled(self, scenario_id: int, enabled: bool) -> None:
        self.db.execute("UPDATE scenarios SET enabled=? WHERE id=?", (int(enabled), scenario_id))
        self.db.connect().commit()


class AppRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def _to_model(self, row: sqlite3.Row) -> AppEntry:
        aliases = _loads(row["aliases_json"], [])
        return AppEntry(
            id=int(row["id"]),
            name=row["name"],
            path=_row_value(row, "path"),
            aliases=[str(item) for item in aliases if isinstance(item, str)],
            working_dir=_row_value(row, "working_dir"),
        )

    def list(self) -> list[AppEntry]:
        return [self._to_model(row) for row in self.db.fetchall("SELECT * FROM apps ORDER BY name COLLATE NOCASE")]

    def get(self, app_id: int) -> AppEntry | None:
        row = self.db.fetchone("SELECT * FROM apps WHERE id=?", (app_id,))
        return self._to_model(row) if row else None

    def find(self, name: str) -> AppEntry | None:
        normalized = name.strip().casefold()
        for app in self.list():
            candidates = [app.name, *app.aliases]
            if normalized in {candidate.strip().casefold() for candidate in candidates}:
                return app
        return None

    def upsert(self, app: AppEntry) -> AppEntry:
        aliases = json.dumps(app.aliases, ensure_ascii=False)
        existing = self.db.fetchone("SELECT id FROM apps WHERE name=?", (app.name,))
        if existing:
            self.db.execute(
                "UPDATE apps SET path=?, aliases_json=?, working_dir=? WHERE id=?",
                (app.path, aliases, app.working_dir, int(existing["id"])),
            )
            app.id = int(existing["id"])
        else:
            cursor = self.db.execute(
                "INSERT INTO apps(name, path, aliases_json, working_dir) VALUES (?, ?, ?, ?)",
                (app.name, app.path, aliases, app.working_dir),
            )
            app.id = int(cursor.lastrowid)
        self.db.connect().commit()
        return app

    def delete(self, app_id: int) -> bool:
        cursor = self.db.execute("DELETE FROM apps WHERE id=?", (app_id,))
        self.db.connect().commit()
        return cursor.rowcount > 0


class SiteRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def _to_model(self, row: sqlite3.Row) -> SiteEntry:
        aliases = _loads(row["aliases_json"], [])
        return SiteEntry(
            id=int(row["id"]),
            name=row["name"],
            url=row["url"],
            aliases=[str(item) for item in aliases if isinstance(item, str)],
            search_url=_row_value(row, "search_url"),
        )

    def list(self) -> list[SiteEntry]:
        return [self._to_model(row) for row in self.db.fetchall("SELECT * FROM sites ORDER BY name COLLATE NOCASE")]

    def find(self, name: str) -> SiteEntry | None:
        normalized = name.strip().casefold()
        for site in self.list():
            if normalized in {candidate.strip().casefold() for candidate in [site.name, *site.aliases]}:
                return site
        return None

    def upsert(self, site: SiteEntry) -> SiteEntry:
        aliases = json.dumps(site.aliases, ensure_ascii=False)
        existing = self.db.fetchone("SELECT id FROM sites WHERE name=?", (site.name,))
        if existing:
            self.db.execute(
                "UPDATE sites SET url=?, aliases_json=?, search_url=? WHERE id=?",
                (site.url, aliases, site.search_url, int(existing["id"])),
            )
            site.id = int(existing["id"])
        else:
            cursor = self.db.execute(
                "INSERT INTO sites(name, url, aliases_json, search_url) VALUES (?, ?, ?, ?)",
                (site.name, site.url, aliases, site.search_url),
            )
            site.id = int(cursor.lastrowid)
        self.db.connect().commit()
        return site

    def delete(self, site_id: int) -> bool:
        cursor = self.db.execute("DELETE FROM sites WHERE id=?", (site_id,))
        self.db.connect().commit()
        return cursor.rowcount > 0


class ChatRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def _to_model(self, row: sqlite3.Row) -> ChatMessage:
        return ChatMessage(
            id=int(row["id"]),
            role=row["role"],
            content=row["content"],
            model=_row_value(row, "model"),
            created_at=_parse_datetime(_row_value(row, "created_at")),
            session_id=_row_value(row, "session_id", "default"),
        )

    def add(self, message: ChatMessage) -> ChatMessage:
        created_at = message.created_at or datetime.now(timezone.utc)
        cursor = self.db.execute(
            "INSERT INTO chat_history(role, content, model, created_at, session_id) VALUES (?, ?, ?, ?, ?)",
            (message.role, message.content, message.model, created_at.isoformat(), message.session_id),
        )
        self.db.connect().commit()
        message.id = int(cursor.lastrowid)
        message.created_at = created_at
        return message

    def recent(self, session_id: str = "default", limit: int = 20) -> list[ChatMessage]:
        rows = self.db.fetchall(
            "SELECT * FROM chat_history WHERE session_id=? ORDER BY id DESC LIMIT ?",
            (session_id, max(1, limit)),
        )
        return [self._to_model(row) for row in reversed(rows)]

    def list(self, session_id: str = "default", limit: int = 200) -> list[ChatMessage]:
        rows = self.db.fetchall(
            "SELECT * FROM chat_history WHERE session_id=? ORDER BY id ASC LIMIT ?",
            (session_id, max(1, limit)),
        )
        return [self._to_model(row) for row in rows]

    def clear(self, session_id: str | None = None) -> int:
        if session_id:
            cursor = self.db.execute("DELETE FROM chat_history WHERE session_id=?", (session_id,))
        else:
            cursor = self.db.execute("DELETE FROM chat_history")
        self.db.connect().commit()
        return cursor.rowcount

    def count(self, session_id: str | None = None) -> int:
        if session_id:
            return int(self.db.scalar("SELECT COUNT(*) FROM chat_history WHERE session_id=?", (session_id,)) or 0)
        return int(self.db.scalar("SELECT COUNT(*) FROM chat_history") or 0)


class SettingsRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def get(self, key: str, default: Any = None) -> Any:
        row = self.db.fetchone("SELECT value_json FROM settings WHERE key=?", (key,))
        if row is None:
            return default
        return _loads(row["value_json"], default)

    def set(self, key: str, value: Any) -> None:
        self.db.execute(
            "INSERT INTO settings(key, value_json) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        self.db.connect().commit()

    def all(self) -> dict[str, Any]:
        return {row["key"]: _loads(row["value_json"], None) for row in self.db.fetchall("SELECT * FROM settings")}

    def delete(self, key: str) -> None:
        self.db.execute("DELETE FROM settings WHERE key=?", (key,))
        self.db.connect().commit()


class LogRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def add(self, level: str, message: str) -> None:
        self.db.execute(
            "INSERT INTO logs(level, message, created_at) VALUES (?, ?, ?)",
            (level.upper(), message[:10000], _now_iso()),
        )
        self.db.connect().commit()

    def recent(self, limit: int = 100) -> list[dict[str, str]]:
        rows = self.db.fetchall("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (max(1, limit),))
        return [
            {
                "id": str(row["id"]),
                "level": row["level"],
                "message": row["message"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def clear(self) -> None:
        self.db.execute("DELETE FROM logs")
        self.db.connect().commit()

    def prune(self, keep: int = 2000) -> None:
        self.db.execute(
            "DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT ?)",
            (max(0, keep),),
        )
        self.db.connect().commit()
