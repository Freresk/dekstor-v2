"""Minimal read-only MCP (Model Context Protocol) stdio server for V3 logs.

Run:  python -m dekstor_v2.operator.mcp_server

Tools are deliberately read-only: status, journal tail, replay by trace id.
They never execute commands, click, type or change files.  A future write
bridge must go through the running V3 app and its local confirmation gate.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from typing import Any

from ..constants import VERSION
from . import journal

log = logging.getLogger(__name__)
SERVER_NAME = "dekstor-v3-journal"
SERVER_VERSION = VERSION

_TOOLS = [
    {
        "name": "v3_status",
        "description": "Read-only: Dekstor V3 version, journal location and recent task summary.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "v3_journal_tail",
        "description": "Read-only: newest V3 journal events (task starts/results/confirmations).",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20}},
            "additionalProperties": False,
        },
    },
    {
        "name": "v3_replay",
        "description": "Read-only replay of a V3 trace id: recorded events/steps. Never executes anything.",
        "inputSchema": {
            "type": "object",
            "properties": {"trace_id": {"type": "string", "minLength": 1}},
            "required": ["trace_id"],
            "additionalProperties": False,
        },
    },
]


def _text_result(payload: Any, *, error: bool = False) -> dict[str, Any]:
    text = json.dumps(payload, ensure_ascii=False, indent=2) if not isinstance(payload, str) else payload
    return {"content": [{"type": "text", "text": text}], "isError": bool(error)}


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    name = str(name or "")
    args = arguments if isinstance(arguments, dict) else {}
    if name == "v3_status":
        summary = journal.journal_summary(limit=10)
        return _text_result({
            "server": SERVER_NAME,
            "version": SERVER_VERSION,
            "pid": __import__("os").getpid(),
            "read_only": True,
            "journal": summary,
        })
    if name == "v3_journal_tail":
        try:
            limit = int(args.get("limit") or 20)
        except (TypeError, ValueError):
            return _text_result("limit должен быть числом", error=True)
        return _text_result({"read_only": True, "events": journal.read_recent(limit)})
    if name == "v3_replay":
        trace_id = str(args.get("trace_id") or "").strip()
        if not trace_id:
            return _text_result("Нужен trace_id (см. v3_journal_tail / task_result.trace_id).", error=True)
        replay = journal.replay_trace(trace_id)
        if not replay.get("found"):
            return _text_result(f"Запись с trace_id {trace_id!r} не найдена.", error=True)
        return _text_result(replay)
    return _text_result(f"Неизвестный инструмент: {name}", error=True)


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC message; returns a response or None for notifications."""
    if not isinstance(message, dict):
        return _error(None, -32600, "Invalid Request")
    msg_id = message.get("id")
    is_notification = "id" not in message
    method = str(message.get("method") or "")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method == "notifications/initialized" or (is_notification and method.startswith("notifications/")):
        return None
    if method == "initialize":
        version = params.get("protocolVersion") if isinstance(params.get("protocolVersion"), str) else "2024-11-05"
        return {
            "jsonrpc": "2.0", "id": msg_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": (
                    "Dekstor V3 journal MCP. Read-only tools: v3_status, v3_journal_tail, v3_replay. "
                    "No tool can execute desktop actions or modify files."
                ),
            },
        }
    if is_notification:
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": _TOOLS}}
    if method == "tools/call":
        result = _call_tool(str(params.get("name") or ""), params.get("arguments") or {})
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    if method in {"resources/list", "prompts/list"}:
        key = "resources" if method == "resources/list" else "prompts"
        return {"jsonrpc": "2.0", "id": msg_id, "result": {key: []}}
    return _error(msg_id, -32601, f"Method not found: {method}")


def main() -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("%s %s started (stdio, read-only)", SERVER_NAME, SERVER_VERSION)
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except Exception as exc:
            response = _error(None, -32700, f"Parse error: {exc}")
        else:
            try:
                response = handle_message(message)
            except Exception as exc:
                log.exception("MCP handler failed")
                response = _error(message.get("id") if isinstance(message, dict) else None, -32603, str(exc))
        if response is not None:
            try:
                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            except Exception:
                log.exception("MCP write failed")
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

