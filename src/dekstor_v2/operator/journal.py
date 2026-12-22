"""Append-only local JSONL journal for V3 tasks (read-only replay).

Inspired by iCode Dive's journal/frames and Freefall's structured logs.
Every V3 task gets a trace id: task_start → task_result; confirmations are
written as separate events.  Replay loads the recorded events and never
executes anything.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ..constants import data_dir

log = logging.getLogger(__name__)
_LOCK = threading.RLock()


def journal_dir() -> Path:
    """Best-effort data/journal directory (portable install, env override, source)."""
    override = os.environ.get("DEKSTOR_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser() / "journal"
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        candidate = Path(local) / "Programs" / "DekstorV3Test" / "data"
        if (candidate / "logs").is_dir() or (candidate / "config.json").is_file():
            return candidate / "journal"
    return data_dir() / "journal"


def new_trace_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _safe(value: Any, depth: int = 0) -> Any:
    """Make details JSON-safe and bounded; never write image bytes/base64."""
    if depth > 5:
        return str(value)[:300]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:2000]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in list(value.items())[:60]:
            key_s = str(key)[:80]
            if any(part in key_s.casefold() for part in ("base64", "image_bytes", "raw_image")):
                continue
            out[key_s] = _safe(item, depth + 1)
        return out
    if isinstance(value, (list, tuple, set)):
        return [_safe(item, depth + 1) for item in list(value)[:60]]
    return str(value)[:500]


def append_event(event: dict[str, Any]) -> None:
    """Append one event as a JSON line to today's local journal."""
    try:
        record = {"ts": _iso_now(), "ts_unix": round(time.time(), 3), **dict(event)}
        folder = journal_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (time.strftime("%Y-%m-%d") + ".jsonl")
        line = json.dumps(_safe(record), ensure_ascii=False)
        with _LOCK:
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
    except Exception as exc:
        log.debug("V3 journal append failed: %s", exc)


def record_task_start(
    text: str, *, source: str = "text", target: str = "", trace_id: str = "", mode: str = "",
) -> str:
    trace_id = trace_id or new_trace_id()
    append_event({
        "event": "task_start", "trace_id": trace_id, "source": source,
        "target": target, "mode": mode, "text": str(text or ""),
    })
    return trace_id


def record_task_result(result: Any, *, trace_id: str, source: str = "text", text: str = "", target: str = "") -> None:
    """Record an OperatorResult (or a dict) without importing the operator."""
    def get(name: str, default: Any = None) -> Any:
        if isinstance(result, dict):
            return result.get(name, default)
        return getattr(result, name, default)

    append_event({
        "event": "task_result",
        "trace_id": trace_id,
        "source": source,
        "text": str(text or ""),
        "target": target,
        "success": bool(get("success", False)),
        "message": str(get("message", "") or "")[:2000],
        "planner": str(get("planner", "") or ""),
        "action": str(get("action", "") or ""),
        "latency_ms": get("latency_ms", None),
        "steps": _safe(get("steps", []) or []),
        "details": _safe(get("details", {}) or {}),
    })


def record_confirmation(
    title: str, text: str, *, request_id: str = "", approved: bool = False,
    timed_out: bool = False, trace_id: str = "",
) -> None:
    append_event({
        "event": "confirmation", "trace_id": trace_id, "request_id": request_id,
        "title": str(title or ""), "text": str(text or ""),
        "approved_once": bool(approved), "timed_out": bool(timed_out),
    })


def _journal_files() -> list[Path]:
    try:
        return sorted(journal_dir().glob("*.jsonl"), key=lambda p: p.name, reverse=True)
    except Exception:
        return []


def read_recent(limit: int = 20) -> list[dict[str, Any]]:
    """Newest events first. Corrupt lines are skipped."""
    limit = max(1, min(int(limit or 20), 500))
    out: list[dict[str, Any]] = []
    for path in _journal_files():
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                item = json.loads(line)
            except Exception:
                continue
            if isinstance(item, dict):
                out.append(item)
                if len(out) >= limit:
                    return out
    return out


def replay_trace(trace_id: str) -> dict[str, Any]:
    """Read-only replay: returns recorded events for a trace; executes nothing."""
    wanted = str(trace_id or "").strip()
    events: list[dict[str, Any]] = []
    if wanted:
        for path in sorted(_journal_files(), key=lambda p: p.name):
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                if isinstance(item, dict) and str(item.get("trace_id") or "") == wanted:
                    events.append(item)
    result_events = [e for e in events if e.get("event") == "task_result"]
    return {
        "trace_id": wanted,
        "found": bool(events),
        "readonly": True,
        "events": events,
        "steps": (result_events[-1].get("steps") if result_events else []) or [],
        "success": bool(result_events[-1].get("success")) if result_events else None,
        "message": (result_events[-1].get("message") if result_events else ""),
    }


def journal_summary(limit: int = 10) -> dict[str, Any]:
    recent = read_recent(limit)
    results = [e for e in recent if e.get("event") == "task_result"]
    return {
        "journal_dir": str(journal_dir()),
        "recent_events": len(recent),
        "recent_results": len(results),
        "tasks": [
            {
                "trace_id": e.get("trace_id"), "text": e.get("text", ""),
                "success": e.get("success"), "planner": e.get("planner", ""),
                "latency_ms": e.get("latency_ms"), "message": str(e.get("message", ""))[:300],
            }
            for e in results[:limit]
        ],
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Dekstor V3 local journal (read-only replay)")
    parser.add_argument("--tail", type=int, default=0, help="print N newest events")
    parser.add_argument("--replay", default="", help="print all events for a trace id")
    parser.add_argument("--summary", action="store_true", help="print recent task summary")
    args = parser.parse_args(argv)
    if args.replay:
        print(json.dumps(replay_trace(args.replay), ensure_ascii=False, indent=2))
    elif args.tail:
        print(json.dumps(read_recent(args.tail), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(journal_summary(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

