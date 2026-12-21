"""Action executor for autonomous commands and scenarios."""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .models import (
    ActionSpec,
    ActionResult,
    ActionType,
    DANGEROUS_SYSTEM_ACTIONS,
    ExecutionResult,
    parse_actions_payload,
)
from .security import evaluate_condition, lookup, render

log = logging.getLogger(__name__)

ConfirmCallback = Callable[[str, str], Awaitable[bool]]

SHELL_EXECUTABLES = {
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "wscript.exe",
    "cscript.exe",
    "mshta.exe",
    "rundll32.exe",
    "regsvr32.exe",
    "bash.exe",
    "wsl.exe",
    "wt.exe",
}


@dataclass(slots=True)
class ActionContext:
    config_provider: Callable[[], Any]
    store: Any = None
    system: Any = None
    apps: Any = None
    sites: Any = None
    tts: Any = None
    event_bus: Any = None
    confirm: ConfirmCallback | None = None
    scenario_runner: Callable[[int, dict[str, Any], "ActionContext"], Awaitable[ExecutionResult]] | None = None
    command_runner: Callable[[str, dict[str, Any]], Awaitable[ExecutionResult]] | None = None
    values: dict[str, Any] = field(default_factory=dict)
    stack: list[str] = field(default_factory=list)
    session_id: str = "default"


def _parse_branch(value: Any, field_name: str) -> list[ActionSpec]:
    if not value:
        return []
    if not isinstance(value, list):
        raise ValueError(f"Ветка «{field_name}» должна быть массивом действий")
    parsed: list[ActionSpec] = []
    for item in value:
        if isinstance(item, ActionSpec):
            parsed.append(item)
        elif isinstance(item, dict):
            parsed.append(ActionSpec.model_validate(item))
        else:
            raise ValueError(f"Ветка «{field_name}» содержит неверный шаг")
    return parsed


def collect_dangerous(actions: list[ActionSpec]) -> list[str]:
    found: list[str] = []
    for action in actions:
        if action.type == ActionType.SYSTEM:
            operation = str(action.params.get("operation", "")).lower()
            if operation in DANGEROUS_SYSTEM_ACTIONS:
                label = str(action.label or action.params.get("description") or operation)
                found.append(label)
        if action.type == ActionType.RUN_APP:
            target = str(action.params.get("name") or action.params.get("path") or "").replace("\\", "/")
            executable = target.rsplit("/", 1)[-1].casefold()
            if executable in SHELL_EXECUTABLES:
                found.append(f"запуск оболочки {executable}")
        if action.type == ActionType.CONDITION:
            for branch in ("then", "else"):
                try:
                    nested = _parse_branch(action.params.get(branch), branch)
                except ValueError:
                    continue
                found.extend(collect_dangerous(nested))
    return found


def describe_actions(actions: list[ActionSpec]) -> str:
    labels: list[str] = []
    names = {
        ActionType.RUN_APP: "запуск приложения",
        ActionType.OPEN_URL: "открытие сайта",
        ActionType.SYSTEM: "системная команда",
        ActionType.APP_ACTION: "действие приложения",
        ActionType.KEYS: "нажатия клавиш",
        ActionType.TYPE_TEXT: "ввод текста",
        ActionType.HTTP_REQUEST: "HTTP-запрос",
        ActionType.DELAY: "задержка",
        ActionType.CONDITION: "условие",
        ActionType.NOTIFY: "уведомление",
        ActionType.SPEAK: "озвучка",
        ActionType.RUN_SCENARIO: "сценарий",
        ActionType.RUN_COMMAND: "команда",
    }
    for action in actions:
        label = action.label or _action_target(action)
        labels.append(f"{names.get(action.type, action.type.value)}: {label}".strip(": "))
    return "; ".join(labels) or "нет действий"


def _action_target(action: ActionSpec) -> str:
    params = action.params
    candidates = (
        params.get("name"),
        params.get("url"),
        params.get("text"),
        params.get("message"),
        params.get("operation"),
        action.type.value,
    )
    for candidate in candidates:
        if candidate:
            return str(candidate)[:100]
    return action.type.value


async def confirm_dangerous(actions: list[ActionSpec], context: ActionContext, title: str = "Опасное действие") -> bool:
    try:
        enabled = bool(context.config_provider().general.confirm_dangerous)
    except Exception:
        enabled = True
    if not enabled:
        return True
    dangerous = collect_dangerous(actions)
    if not dangerous:
        return True
    if context.confirm is None:
        return False
    text = "Dekstor запрашивает подтверждение:\n\n" + "\n".join(f"• {item}" for item in dangerous)
    text += "\n\nПродолжить?"
    return await context.confirm(title, text)


class ActionExecutor:
    def __init__(self, config_provider: Callable[[], Any]) -> None:
        self.config_provider = config_provider

    async def execute(self, actions: list[ActionSpec], context: ActionContext) -> ExecutionResult:
        if not actions:
            return ExecutionResult.fail("Сценарий не содержит действий")
        results: list[ActionResult] = []
        overall = True
        last_message = ""
        last_data: dict[str, Any] = {}
        for index, action in enumerate(actions, start=1):
            if context.stack.count("scenario") > 20:
                return ExecutionResult.fail("Превышена глубина вложенности сценариев")
            try:
                success, message, data = await self.execute_one(action, context)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("Action %s failed", action.type)
                success, message, data = False, f"Ошибка шага {index}: {exc}", {}
            result = ActionResult(
                index=index,
                type=action.type.value,
                success=success,
                message=message,
                data=data,
            )
            results.append(result)
            last_message = message
            last_data = data
            last_payload = {"success": success, "message": message, "data": data}
            context.values["last"] = last_payload
            context.values["result"] = last_payload
            for key, value in data.items():
                context.values.setdefault(key, value)
            if not success:
                overall = False
                if not bool(action.params.get("continue_on_error", False)):
                    break
        return ExecutionResult(
            success=overall,
            message=last_message or ("Готово" if overall else "Не удалось выполнить действие"),
            data=last_data,
            action_results=[item.model_dump(mode="json") for item in results],
            error=None if overall else last_message,
        )

    async def execute_one(self, action: ActionSpec, context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        params = render(action.params, context.values)
        handler = getattr(self, f"_action_{action.type.value}", None)
        if handler is None:
            raise ValueError(f"Неизвестный тип действия: {action.type.value}")
        return await handler(params, context)

    # ------------------------------------------------------------------
    # Individual actions.
    # ------------------------------------------------------------------
    async def _action_delay(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        del context
        try:
            milliseconds = max(0, min(300_000, int(params.get("ms", 0))))
        except (TypeError, ValueError) as exc:
            raise ValueError("Задержка должна быть числом миллисекунд") from exc
        await asyncio.sleep(milliseconds / 1000)
        return True, f"Пауза {milliseconds} мс", {"ms": milliseconds}

    async def _action_open_url(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        if context.sites is None:
            raise RuntimeError("Сервис сайтов недоступен")
        message, data = await asyncio.to_thread(context.sites.open_url, str(params.get("url", "")))
        return True, message, data

    async def _action_run_app(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        if context.apps is None:
            raise RuntimeError("Сервис приложений недоступен")
        name = str(params.get("name") or params.get("path") or "").strip()
        args = params.get("args") or []
        if not isinstance(args, list):
            args = [str(args)]
        working_dir = str(params.get("working_dir", ""))
        message, data = await asyncio.to_thread(context.apps.launch, name, [str(arg) for arg in args], working_dir)
        return True, message, data

    async def _action_system(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        if context.system is None:
            raise RuntimeError("Системные команды недоступны")
        operation = str(params.pop("operation", "")).strip()
        if not operation:
            raise ValueError("Не указана системная операция")
        message, data = await asyncio.to_thread(context.system.run, operation, **params)
        return True, message, data

    async def _action_app_action(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        if context.apps is None:
            raise RuntimeError("Сервис приложений недоступен")
        app = str(params.pop("app", "")).strip()
        action = str(params.pop("action", "")).strip()
        if not app or not action:
            raise ValueError("Для действия приложения укажите app и action")
        message, data = await asyncio.to_thread(context.apps.action, app, action, **params)
        return True, message, data

    async def _action_keys(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        del context
        keys = params.get("keys")
        if isinstance(keys, str):
            keys = [part.strip() for part in keys.split("+") if part.strip()]
        if not isinstance(keys, list) or not keys:
            raise ValueError("Укажите массив клавиш")
        try:
            import pyautogui
        except ImportError as exc:
            raise RuntimeError("Для нажатий клавиш установите pyautogui.") from exc
        if len(keys) == 1:
            pyautogui.press(str(keys[0]))
        else:
            pyautogui.hotkey(*[str(key) for key in keys])
        return True, f"Нажатие: {'+'.join(str(key) for key in keys)}", {"keys": keys}

    async def _action_type_text(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        del context
        text = str(params.get("text", ""))
        if not text:
            raise ValueError("Пустой текст для ввода")
        try:
            import pyautogui
        except ImportError as exc:
            raise RuntimeError("Для ввода текста установите pyautogui.") from exc
        if text.isascii():
            interval = max(0.0, min(0.2, float(params.get("interval", 0.01))))
            pyautogui.write(text, interval=interval)
        else:
            _set_clipboard_text(text)
            time.sleep(0.05)
            pyautogui.hotkey("ctrl", "v")
        return True, f"Введён текст ({len(text)} симв.)", {"length": len(text)}

    async def _action_http_request(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        import httpx

        url = str(params.get("url", "")).strip()
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("HTTP-действие поддерживает только http:// и https://")
        method = str(params.get("method", "GET")).upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}:
            raise ValueError(f"Неподдерживаемый HTTP-метод: {method}")
        headers = params.get("headers") or {}
        if not isinstance(headers, dict):
            raise ValueError("headers должен быть объектом")
        timeout = max(1.0, min(30.0, float(params.get("timeout", 10.0))))
        payload: dict[str, Any] = {
            "headers": {str(key): str(value) for key, value in headers.items()},
        }
        if "json" in params:
            payload["json"] = params["json"]
        elif "body" in params:
            payload["content"] = str(params["body"])
        limit = max(16, int(self.config_provider().advanced.max_http_response_kb)) * 1024
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                response = await client.request(method, url, **payload)
        except httpx.TimeoutException as exc:
            raise RuntimeError("HTTP-запрос превысил таймаут") from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"HTTP-ошибка: {exc}") from exc
        raw = response.content[:limit]
        text = raw.decode(response.encoding or "utf-8", errors="replace")
        parsed: Any = None
        try:
            if "json" in response.headers.get("content-type", "").lower():
                parsed = json.loads(text)
        except (ValueError, TypeError):
            parsed = None
        json_path = str(params.get("json_path", "")).strip()
        extracted: Any = parsed
        if json_path and parsed is not None:
            extracted = lookup({"value": parsed}, f"value.{json_path}", default=None)
            if extracted is None and json_path:
                raise RuntimeError(f"В JSON-ответе нет пути «{json_path}»")
        data = {
            "status": response.status_code,
            "text": text,
            "json": parsed,
            "value": extracted,
            "url": str(response.url),
        }
        success = response.status_code < 400
        return success, f"HTTP {response.status_code} ({len(text)} симв.)", data

    async def _action_condition(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        variables = dict(context.values)
        variables["last"] = context.values.get("last", {})
        variables["result"] = context.values.get("result", {})
        matched = evaluate_condition(params, variables)
        branch_name = "then" if matched else "else"
        branches = _parse_branch(params.get(branch_name), branch_name)
        if not branches:
            return True, f"Условие: {'да' if matched else 'нет'} (ветка пуста)", {"condition": matched}
        result = await self.execute(branches, context)
        return result.success, f"Условие: {'да' if matched else 'нет'}. {result.message}", {
            "condition": matched,
            **result.data,
        }

    async def _action_notify(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        title = str(params.get("title", "Dekstor"))
        message = str(params.get("message", ""))
        if not message:
            raise ValueError("Пустое уведомление")
        if context.event_bus is not None:
            context.event_bus.notification.emit(title, message)
        log.info("Notification: %s — %s", title, message)
        return True, message, {"title": title, "message": message}

    async def _action_speak(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        text = str(params.get("text", "")).strip()
        if not text:
            raise ValueError("Пустой текст озвучки")
        if context.tts is None:
            raise RuntimeError("Синтез речи недоступен")
        await context.tts.speak_async(text, params.get("voice"))
        return True, f"Озвучено: {text[:80]}", {"text": text}

    async def _action_run_scenario(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        if context.scenario_runner is None or context.store is None:
            raise RuntimeError("Сценарии недоступны")
        scenario = None
        if params.get("scenario_id"):
            scenario = context.store.scenarios.get(int(params["scenario_id"]))
        elif params.get("name"):
            scenario = context.store.scenarios.find_by_name(str(params["name"]))
        if scenario is None or scenario.id is None:
            raise RuntimeError("Сценарий не найден")
        if str(scenario.id) in context.stack:
            raise RuntimeError("Обнаружена рекурсия сценариев")
        result = await context.scenario_runner(scenario.id, context.values, context)
        return result.success, result.message, result.data

    async def _action_run_command(self, params: dict[str, Any], context: ActionContext) -> tuple[bool, str, dict[str, Any]]:
        if context.command_runner is None:
            raise RuntimeError("Команды недоступны")
        name = str(params.get("name", "")).strip()
        if not name:
            raise ValueError("Не указано имя команды")
        result = await context.command_runner(name, dict(params.get("args") or {}))
        return result.success, result.message, result.data


def _set_clipboard_text(text: str) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Ввод не-ASCII текста поддерживается только в Windows")
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    data = (text + "\x00").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(0x0002, len(data))
    if not handle:
        raise RuntimeError("Не удалось выделить память для буфера обмена")
    pointer = kernel32.GlobalLock(handle)
    try:
        ctypes.memmove(pointer, data, len(data))
    finally:
        kernel32.GlobalUnlock(handle)
    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(handle)
        raise RuntimeError("Буфер обмена занят")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(13, handle):  # CF_UNICODETEXT
            raise RuntimeError("Не удалось записать текст в буфер обмена")
    finally:
        user32.CloseClipboard()
