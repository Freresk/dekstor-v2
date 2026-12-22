"""Small, budgeted UI Automation target layer for the V3 operator.

Inspired by Opensky/localdive/Open Skydive: first look for a named Windows
control (button, link, edit, list item...) through UI Automation, then fall
back to vision_click / raw pixels when the app exposes no useful tree
(browsers' web contents, games, canvases).

Labels from UIA are untrusted data — they are hints for the model, never
instructions.  Only visible, enabled, non-password controls are exposed.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from typing import Any

log = logging.getLogger(__name__)


class UIAError(RuntimeError):
    pass


_ROLE_MAP = {
    "ButtonControl": "button",
    "SplitButtonControl": "splitbutton",
    "HyperlinkControl": "link",
    "EditControl": "edit",
    "CheckBoxControl": "checkbox",
    "RadioButtonControl": "radio",
    "ComboBoxControl": "combobox",
    "ListItemControl": "listitem",
    "MenuItemControl": "menuitem",
    "TabItemControl": "tab",
    "TreeItemControl": "treeitem",
    "DataItemControl": "dataitem",
}

_SKIP_TITLE_PARTS = (
    "google chrome", "microsoft edge", "яндекс браузер", "yandex browser",
    "мир танков", "tanki", "valorant", "counter-strike", "dota 2",
)


def _norm(value: Any) -> str:
    text = " ".join(str(value or "").strip().casefold().replace("ё", "е").split())
    return text.strip(" .,:;!?«»\"'()[]{}")


def snapshot_window(
    window: str = "",
    *,
    limit: int = 45,
    max_depth: int = 8,
    time_budget: float = 0.7,
    max_visited: int = 700,
) -> dict[str, Any]:
    """Return visible actionable UIA controls of a window (synchronous)."""
    started = time.monotonic()
    result: dict[str, Any] = {
        "window": "", "hwnd": 0, "elements": [], "truncated": False,
        "skipped": "", "elapsed": 0.0,
    }
    try:
        import pythoncom
        import win32gui
        import uiautomation as auto

        from ..integrations.system.vision import find_window
    except Exception as exc:
        result["skipped"] = f"unavailable: {exc}"
        return result
    try:
        pythoncom.CoInitialize()
    except Exception:
        pass
    try:
        found = find_window(window) if window else None
        if window and found is None:
            # Do not silently inspect a different foreground window when the
            # requested/target window is gone — the Agent would act on the
            # wrong app.
            result["skipped"] = "window not found"
            return result
        if found is None:
            hwnd = int(win32gui.GetForegroundWindow() or 0)
            title = str(win32gui.GetWindowText(hwnd) or "")
        else:
            hwnd, title = int(found[0]), str(found[1])
        result["window"] = title
        result["hwnd"] = hwnd
        if not hwnd or not title or not bool(win32gui.IsWindow(hwnd)):
            result["skipped"] = "no window"
            return result
        low_title = title.casefold()
        if "dekstor" in low_title or "skydive" in low_title:
            result["skipped"] = "own window"
            return result
        if any(part in low_title for part in _SKIP_TITLE_PARTS):
            result["skipped"] = "app uses custom rendering (vision is primary)"
            return result
        try:
            if win32gui.IsIconic(hwnd):
                result["skipped"] = "minimized"
                return result
            wl, wt, wr, wb = win32gui.GetWindowRect(hwnd)
        except Exception:
            wl = wt = 0
            wr = wb = 0
        auto.SetGlobalSearchTimeout(min(1.0, max(0.4, time_budget)))
        try:
            root = auto.ControlFromHandle(hwnd)
        except Exception as exc:
            result["skipped"] = f"root unavailable: {exc}"
            return result
        if root is None:
            result["skipped"] = "root unavailable"
            return result
        window_area = max(1, (wr - wl) * (wb - wt))
        deadline = started + max(0.15, time_budget)
        queue: deque[tuple[Any, int]] = deque()
        try:
            queue.append((root, 0))
        except Exception:
            pass
        visited = 0
        elements: list[dict[str, Any]] = []
        while queue and len(elements) < limit and visited < max_visited and time.monotonic() < deadline:
            try:
                control, depth = queue.popleft()
            except Exception:
                break
            if depth >= max_depth:
                continue
            try:
                children = control.GetChildren()
            except Exception:
                continue
            for child in children:
                visited += 1
                if visited > max_visited or time.monotonic() >= deadline:
                    result["truncated"] = True
                    break
                try:
                    ctype = str(getattr(child, "ControlTypeName", "") or "")
                    role = _ROLE_MAP.get(ctype)
                    # Walk containers even if they are not actionable themselves.
                    if depth + 1 < max_depth:
                        queue.append((child, depth + 1))
                    if not role:
                        continue
                    if bool(getattr(child, "IsOffscreen", False)):
                        continue
                    if not bool(getattr(child, "IsEnabled", True)):
                        continue
                    if bool(getattr(child, "IsPassword", False)):
                        continue
                    name = str(
                        getattr(child, "Name", "")
                        or getattr(child, "HelpText", "")
                        or getattr(child, "AutomationId", "")
                        or ""
                    ).strip()
                    automation_id = str(getattr(child, "AutomationId", "") or "")
                    if not name:
                        if role != "edit":
                            continue
                        name = "(поле ввода)"
                    low_name = name.casefold()
                    if (
                        ("password" in low_name or "пароль" in low_name or "passcode" in low_name)
                        and role in {"edit", "document", "text"}
                    ):
                        continue
                    rect = child.BoundingRectangle
                    left, top = int(rect.left), int(rect.top)
                    right, bottom = int(rect.right), int(rect.bottom)
                    width, height = right - left, bottom - top
                    if width < 4 or height < 4:
                        continue
                    if wr > wl and wb > wt:
                        if right < wl - 2 or left > wr + 2 or bottom < wt - 2 or top > wb + 2:
                            continue
                        if width * height > window_area * 0.78:
                            continue
                    try:
                        focused = bool(getattr(child, "HasKeyboardFocus", False))
                    except Exception:
                        focused = False
                    elements.append({
                        "idx": len(elements) + 1,
                        "name": name[:100],
                        "role": role,
                        "x": (left + right) // 2,
                        "y": (top + bottom) // 2,
                        "left": left, "top": top, "width": width, "height": height,
                        "focused": focused,
                        "automation_id": automation_id[:100],
                    })
                    if len(elements) >= limit:
                        result["truncated"] = True
                        break
                except Exception:
                    continue
        result["elements"] = elements
        return result
    except Exception as exc:
        result["skipped"] = f"error: {exc}"
        return result
    finally:
        result["elapsed"] = round(time.monotonic() - started, 3)
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def format_snapshot(snapshot: dict[str, Any], limit: int = 36, task: str = "") -> str:
    """Compact text block for the Skydive prompt.

    When task text is given, controls whose name occurs in the task are placed
    first — the model then sees the likely target even in a large Explorer/
    Word tree (live alpha.53: files were beyond the first 34 controls, so the
    model wasted several vision_click steps before discovering UIA).
    """
    elements = list(snapshot.get("elements") or [])
    if not elements:
        reason = snapshot.get("skipped") or "элементы не найдены"
        return f"UIA недоступен для этого окна ({reason}); используй скриншот и vision_click."
    matched_count = 0
    if task:
        import re as _re

        task_norm = _norm(task)
        tokens = {t for t in _re.findall(r"[a-zа-я0-9]{3,}", task_norm)}

        def _relevance(item: dict[str, Any]) -> tuple[int, int, int]:
            name_norm = _norm(item.get("name"))
            if not name_norm or len(name_norm) < 3:
                return (0, 0, 0)
            name_tokens = set(_re.findall(r"[a-zа-я0-9]{3,}", name_norm))
            exact = 2 if name_norm in task_norm else 0
            overlap = len(name_tokens & tokens)
            return (exact, overlap, len(name_norm))

        indexed = list(enumerate(elements))
        scored = [(i, item, _relevance(item)) for i, item in indexed]
        scored.sort(key=lambda row: (-(row[2][0] * 10 + row[2][1]), row[0]))
        matched_count = sum(1 for _, _, rel in scored if rel[0] or rel[1])
        # matched elements first, everything else in original tree order
        elements = [item for _, item, _ in scored]
    lines = [
        f"Окно UIA «{snapshot.get('window', '')}». Координаты — центр элемента на экране "
        "(используй tool uia_click name=… window=…, не пиксельные координаты):"
    ]
    if matched_count:
        lines.append(f"Сначала элементы, подходящие к задаче ({matched_count}); остальные — ниже.")
    for item in elements[:limit]:
        suffix = " [focused]" if item.get("focused") else ""
        lines.append(
            f"[{item['idx']}] {item['role']} «{item['name'][:70]}» ({item['x']},{item['y']}){suffix}"
        )
    if len(elements) > limit or snapshot.get("truncated"):
        lines.append("(список сокращён; при отсутствии нужного элемента используй vision_click)")
    return "\n".join(lines)


def _role_matches(actual: str, wanted: str) -> bool:
    if not wanted:
        return True
    want = _norm(wanted).removesuffix("control")
    return _norm(actual).removesuffix("control") == want


def select_element(snapshot: dict[str, Any], name: str, role: str = "", nth: int = 1) -> dict[str, Any]:
    """Pick the best visible UIA element matching a name (exact then substring)."""
    wanted = _norm(name)
    if not wanted:
        raise UIAError("Не указано имя элемента UIA.")
    elements = [item for item in (snapshot.get("elements") or []) if _role_matches(str(item.get("role") or ""), role)]
    exact = [item for item in elements if _norm(item.get("name")) == wanted]
    partial = [
        item for item in elements
        if len(wanted) >= 3 and (wanted in _norm(item.get("name")) or _norm(item.get("name")) in wanted)
    ]
    candidates = exact or partial
    if not candidates:
        available = ", ".join(str(item.get("name")) for item in elements[:12])
        raise UIAError(
            f"В UIA-дереве окна «{snapshot.get('window', '')}» нет элемента «{name}»"
            + (f" (роль {role})" if role else "")
            + (f". Доступно: {available}" if available else "")
        )
    try:
        index = max(1, int(nth)) - 1
    except Exception:
        index = 0
    if index >= len(candidates):
        raise UIAError(f"Найдено только {len(candidates)} подходящих элементов «{name}».")
    chosen = dict(candidates[index])
    chosen["matched_candidates"] = len(candidates)
    return chosen


def click_by_name(
    name: str,
    window: str = "",
    role: str = "",
    nth: int = 1,
    *,
    time_budget: float = 1.1,
) -> dict[str, Any]:
    """Find a named UIA control, focus its window and click its visible center."""
    from ..integrations.system.vision import find_window, reveal_window
    from .desktop_input import send_click

    started = time.monotonic()
    snap = snapshot_window(window, limit=80, max_depth=9, time_budget=time_budget, max_visited=1100)
    if not snap.get("elements"):
        # Some apps populate their UIA tree a moment after opening/focusing.
        time.sleep(0.35)
        snap = snapshot_window(window, limit=80, max_depth=9, time_budget=time_budget, max_visited=1100)
    chosen = select_element(snap, name, role, nth)
    actual_title = str(snap.get("window") or window or "")
    hwnd = int(snap.get("hwnd") or 0)
    target_hwnd = hwnd
    if not target_hwnd:
        found = find_window(actual_title)
        if found is None:
            raise UIAError(f"Окно «{actual_title}» не найдено для UIA-клика.")
        target_hwnd = int(found[0])
    try:
        import win32gui

        if win32gui.IsIconic(target_hwnd):
            restored = reveal_window(actual_title)
            if restored is not None:
                target_hwnd, actual_title = int(restored[0]), str(restored[1])
            time.sleep(0.2)
        win32gui.SetForegroundWindow(target_hwnd)
        time.sleep(0.18)
        fg = int(win32gui.GetForegroundWindow() or 0)
        fg_title = str(win32gui.GetWindowText(fg) or "")
        if fg != target_hwnd and actual_title not in fg_title:
            raise UIAError(f"Не удалось вывести окно «{actual_title}» на передний план для UIA-клика.")
    except UIAError:
        raise
    except Exception as exc:
        raise UIAError(f"Не удалось сфокусировать окно для UIA-клика: {exc}") from exc
    x, y = int(chosen["x"]), int(chosen["y"])
    send_click(x, y)
    time.sleep(0.35)
    return {
        "name": chosen.get("name"),
        "role": chosen.get("role"),
        "x": x,
        "y": y,
        "window": actual_title,
        "focused_before": bool(chosen.get("focused")),
        "matched_candidates": chosen.get("matched_candidates"),
        "source": "uia",
        "elapsed": round(time.monotonic() - started, 3),
    }
