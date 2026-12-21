"""Pydantic domain models shared by storage, services and the UI."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ActionType(str, Enum):
    RUN_APP = "run_app"
    OPEN_URL = "open_url"
    SYSTEM = "system"
    APP_ACTION = "app_action"
    KEYS = "keys"
    TYPE_TEXT = "type_text"
    HTTP_REQUEST = "http_request"
    DELAY = "delay"
    CONDITION = "condition"
    NOTIFY = "notify"
    SPEAK = "speak"
    RUN_SCENARIO = "run_scenario"
    RUN_COMMAND = "run_command"


class TriggerType(str, Enum):
    PHRASE = "phrase"
    HOTKEY = "hotkey"
    SCHEDULE = "schedule"
    APP_START = "app_start"
    EVENT = "event"
    MANUAL = "manual"


class RouteKind(str, Enum):
    BUILTIN = "builtin"
    COMMAND = "command"
    SCENARIO = "scenario"
    AI = "ai"
    NONE = "none"


class ActionSpec(BaseModel):
    """One autonomous action. ``params`` is intentionally open for extensions."""

    model_config = ConfigDict(extra="allow")

    type: ActionType
    params: dict[str, Any] = Field(default_factory=dict)
    label: str | None = None

    @field_validator("params", mode="before")
    @classmethod
    def _params_must_be_mapping(cls, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError("params должен быть объектом JSON")
        return value


class TriggerSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: TriggerType = TriggerType.PHRASE
    value: str = ""
    hotkey: str | None = None
    cron: str | None = None
    event: str | None = None

    @field_validator("value", "hotkey", "cron", "event", mode="before")
    @classmethod
    def _none_to_empty(cls, value: Any) -> Any:
        return "" if value is None else value


class UserCommand(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int | None = None
    name: str
    trigger_type: TriggerType = TriggerType.PHRASE
    trigger_value: str = ""
    actions: list[ActionSpec] = Field(default_factory=list)
    enabled: bool = True
    created_at: datetime = Field(default_factory=utc_now)

    @property
    def trigger_spec(self) -> TriggerSpec:
        if self.trigger_type == TriggerType.HOTKEY:
            return TriggerSpec(type=self.trigger_type, hotkey=self.trigger_value, value=self.trigger_value)
        if self.trigger_type == TriggerType.SCHEDULE:
            return TriggerSpec(type=self.trigger_type, cron=self.trigger_value, value=self.trigger_value)
        if self.trigger_type == TriggerType.EVENT:
            return TriggerSpec(type=self.trigger_type, event=self.trigger_value, value=self.trigger_value)
        return TriggerSpec(type=self.trigger_type, value=self.trigger_value)


class Scenario(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int | None = None
    name: str
    description: str = ""
    trigger: TriggerSpec = Field(default_factory=TriggerSpec)
    steps: list[ActionSpec] = Field(default_factory=list)
    enabled: bool = True
    created_at: datetime = Field(default_factory=utc_now)

    @property
    def triggers(self) -> list[TriggerSpec]:
        return [self.trigger]


class AppEntry(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int | None = None
    name: str
    path: str = ""
    aliases: list[str] = Field(default_factory=list)
    working_dir: str = ""


class SiteEntry(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int | None = None
    name: str
    url: str
    aliases: list[str] = Field(default_factory=list)
    search_url: str = ""


class ChatMessage(BaseModel):
    id: int | None = None
    role: Literal["user", "assistant", "system", "tool"]
    content: str
    model: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    session_id: str = "default"


class ExecutionResult(BaseModel):
    success: bool
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    action_results: list[dict[str, Any]] = Field(default_factory=list)
    requires_confirmation: bool = False

    @classmethod
    def ok(cls, message: str = "", **data: Any) -> "ExecutionResult":
        return cls(success=True, message=message, data=data)

    @classmethod
    def fail(cls, message: str, error: str | None = None) -> "ExecutionResult":
        return cls(success=False, message=message, error=error or message)


class ScenarioResult(ExecutionResult):
    scenario_id: int | None = None
    scenario_name: str = ""


class RouteResult(BaseModel):
    kind: RouteKind
    text: str = ""
    command_name: str = ""
    result: ExecutionResult | None = None
    response: str = ""
    scenario_id: int | None = None


class AppState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ERROR = "error"


class ActionResult(BaseModel):
    index: int
    type: str
    success: bool
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


DANGEROUS_SYSTEM_ACTIONS: frozenset[str] = frozenset(
    {
        "shutdown",
        "restart",
        "sleep",
        "hibernate",
        "lock",
        "kill_process",
        "service_start",
        "service_stop",
        "empty_recycle_bin",
    }
)

DANGEROUS_ACTION_TYPES: frozenset[ActionType] = frozenset(
    {
        ActionType.SYSTEM,
        ActionType.APP_ACTION,
    }
)


ACTION_REQUIRED_FIELDS: dict[ActionType, tuple[str, ...]] = {
    ActionType.RUN_APP: ("name",),
    ActionType.OPEN_URL: ("url",),
    ActionType.SYSTEM: ("operation",),
    ActionType.APP_ACTION: ("app", "action"),
    ActionType.KEYS: ("keys",),
    ActionType.TYPE_TEXT: ("text",),
    ActionType.HTTP_REQUEST: ("url",),
    ActionType.DELAY: ("ms",),
    ActionType.CONDITION: ("condition",),
    ActionType.NOTIFY: ("message",),
    ActionType.SPEAK: ("text",),
    ActionType.RUN_SCENARIO: ("scenario_id",),
    ActionType.RUN_COMMAND: ("name",),
}


def validate_action(action: ActionSpec) -> list[str]:
    """Return human-readable validation errors for one action."""
    errors: list[str] = []
    required = ACTION_REQUIRED_FIELDS.get(action.type, ())
    for field in required:
        if action.params.get(field) in (None, "", []):
            errors.append(f"Действие «{action.type.value}»: не заполнено поле «{field}»")
    if action.type == ActionType.DELAY:
        try:
            if int(action.params.get("ms", 0)) < 0:
                errors.append("Задержка не может быть отрицательной")
        except (TypeError, ValueError):
            errors.append("Задержка должна быть числом миллисекунд")
    if action.type == ActionType.HTTP_REQUEST:
        url = str(action.params.get("url", ""))
        if url and not url.lower().startswith(("http://", "https://")):
            errors.append("HTTP-запрос поддерживает только http:// или https://")
        method = str(action.params.get("method", "GET")).upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}:
            errors.append(f"Неподдерживаемый HTTP-метод: {method}")
    if action.type == ActionType.KEYS:
        keys = action.params.get("keys")
        if not isinstance(keys, list) and keys:
            errors.append("Поле keys должно быть массивом клавиш")
    if action.type == ActionType.CONDITION:
        params = action.params
        has_expression = bool(params.get("condition") or params.get("expression"))
        has_comparison = params.get("left") is not None and params.get("op")
        if not (has_expression or has_comparison):
            errors.append("Условие: укажите expression или left/op/right")
        for branch in ("then", "else"):
            value = params.get(branch, [])
            if value and not isinstance(value, list):
                errors.append(f"Условие: ветка «{branch}» должна быть массивом действий")
    return errors


def validate_actions(actions: list[ActionSpec]) -> list[str]:
    errors: list[str] = []
    if not actions:
        errors.append("Добавьте хотя бы одно действие")
    for index, action in enumerate(actions, start=1):
        for error in validate_action(action):
            errors.append(f"Шаг {index}: {error}")
    return errors


def parse_actions_payload(payload: Any) -> list[ActionSpec]:
    """Parse JSON actions, raising ``ValueError`` with a Russian message."""
    if not isinstance(payload, list):
        raise ValueError("actions_json должен быть массивом действий")
    result: list[ActionSpec] = []
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Шаг {index}: ожидался объект JSON")
        try:
            result.append(ActionSpec.model_validate(item))
        except Exception as exc:  # pydantic ValidationError
            raise ValueError(f"Шаг {index}: {exc}") from exc
    return result


def actions_to_payload(actions: list[ActionSpec]) -> list[dict[str, Any]]:
    return [action.model_dump(mode="json", exclude_none=True) for action in actions]
