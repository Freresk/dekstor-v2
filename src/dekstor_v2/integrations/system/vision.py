"""Local window OCR + Vision-guided click for buttons without a UIA name.

Everything here is local: Windows.Media.Ocr (built into Windows) and the
configured Ollama vision model.  Screenshots are written to the app cache,
used for one operation and deleted; nothing is sent to a cloud provider.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Awaitable, Callable

from ...constants import cache_dir
from ...core.command_policy import is_disruptive_action
from .automation import UIAutomationService

log = logging.getLogger(__name__)

ConfirmCallback = Callable[[str, str], Awaitable[bool]]

_OCR_ALIASES = {
    "лайк": ("нравится", "like", "лайк", "понравилось"),
    "нравится": ("нравится", "like", "лайк"),
    "подписаться": ("подписаться", "подписка", "subscribe"),
    "подписка": ("подписаться", "подписка", "subscribe"),
    "отправить": ("отправить", "send"),
    "создать": ("создать", "create", "новый"),
    "удалить": ("удалить", "delete"),
    "назад": ("назад", "back"),
    "вперёд": ("вперёд", "вперед", "next"),
}


class VisionError(RuntimeError):
    pass


@dataclass(slots=True)
class WindowShot:
    hwnd: int
    title: str
    left: int
    top: int
    width: int
    height: int
    path: Path


@dataclass(slots=True)
class OcrCandidate:
    mark: int
    text: str
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    def label(self) -> str:
        return f"№{self.mark} «{self.text}»"


def _norm(text: str) -> str:
    text = (text or "").casefold().replace("ё", "е")
    text = re.sub(r"[^\w\s-]", " ", text)
    return " ".join(text.split())


# Descriptions like "третья ссылка" or "первое видео" need visual counting,
# not a small OCR-text lookup.  They must go through the vision model.
_ORDINAL_WORD = (
    r"(?:перв(?:ая|ое|ый|ую|ого|ой|ым|ых|ые|ом)|"
    r"втор(?:ая|ое|ой|ую|ого|ым|ых|ые|ом)|"
    r"трет(?:ья|ье|ий|ью|ьего|ьей|ьим|ьих|ьи|ьем)|"
    r"четверт(?:ая|ое|ый|ую|ого|ой|ым|ых|ые|ом)|"
    r"пят(?:ая|ое|ый|ую|ого|ой|ым|ых|ые|ом)|"
    r"шест(?:ая|ое|ой|ую|ого|ым|ых|ые|ом)|"
    r"седьм(?:ая|ое|ой|ую|ого|ым|ых|ые|ом)|"
    r"восьм(?:ая|ое|ой|ую|ого|ым|ых|ые|ом)|"
    r"девят(?:ая|ое|ый|ую|ого|ой|ым|ых|ые|ом)|"
    r"десят(?:ая|ое|ый|ую|ого|ой|ым|ых|ые|ом)|"
    r"последн(?:яя|ее|ий|юю|его|ей|им|их|ие|ем)|"
    r"следующ(?:ая|ее|ий|ую|его|ей|им|их|ие|ем)|"
    r"предыдущ(?:ая|ее|ий|ую|его|ей|им|их|ие|ем))"
)
_POSITIONAL_NOUN = r"(?:ссылк\w*|результат\w*|лент\w*|миниатюр\w*|ролик\w*|видео)"
_POSITIONAL_QUERY = re.compile(
    rf"\b{_ORDINAL_WORD}\b|\b{_POSITIONAL_NOUN}\b"
)


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    import ctypes
    from ctypes import wintypes

    try:
        rect = wintypes.RECT()
        result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)
        )
        if result == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        pass
    import win32gui

    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    return int(left), int(top), int(right), int(bottom)


def find_window(title: str) -> tuple[int, str] | None:
    """Find a visible top-level window whose title contains ``title``."""
    try:
        import win32gui
    except Exception as exc:
        raise VisionError("Для Vision-кликов нужен pywin32.") from exc
    wanted = (title or "").strip().casefold()
    if not wanted:
        return None
    matches: list[tuple[int, str, bool]] = []
    foreground = 0
    try:
        foreground = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        pass

    def _callback(hwnd, _extra) -> None:
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            text = str(win32gui.GetWindowText(hwnd) or "").strip()
            if text and wanted in text.casefold():
                matches.append((hwnd, text, bool(win32gui.IsIconic(hwnd))))
        except Exception:
            return

    win32gui.EnumWindows(_callback, None)
    if not matches:
        return None
    # Prefer the Chrome window the user/Agent is actually looking at.  With
    # several Chrome windows ("YouTube – Google Chrome", "доктор дум – Поиск
    # в Google – Google Chrome") sorting by title length picked YouTube and
    # vision_click looked at the wrong window.
    matches.sort(
        key=lambda item: (
            item[2],
            item[0] != foreground,
            item[1].casefold() != wanted,
            len(item[1]),
        )
    )
    hwnd, text, _iconic = matches[0]
    return int(hwnd), text


def reveal_window(title: str) -> tuple[int, str] | None:
    """Show a running app even if its window is hidden in the tray/minimized.

    Discord's close button hides the main window, so find_window() (visible
    windows only) returned None and open_app() launched a second process that
    never showed a window.  Restoring the existing hidden window is instant.
    """
    try:
        import win32con
        import win32gui
    except Exception:
        return None
    wanted = (title or "").strip().casefold()
    if not wanted:
        return None
    matches: list[tuple[int, str, int, bool]] = []

    def _callback(hwnd, _extra) -> None:
        try:
            text = str(win32gui.GetWindowText(hwnd) or "").strip()
            low = text.casefold()
            if not text or wanted not in low:
                return
            if "overlay" in low or "input trap" in low or "hardwaremonitor" in low:
                return
            iconic = bool(win32gui.IsIconic(hwnd))
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            area = max(0, right - left) * max(0, bottom - top)
            # A minimized window reports (-32000,-32000,-31840,-31972); its
            # area is tiny, so only ignore small windows when they aren't
            # minimized.
            if not iconic and area < 10000:
                return
            matches.append((hwnd, text, area, iconic))
        except Exception:
            return

    win32gui.EnumWindows(_callback, None)
    if not matches:
        return None
    foreground = 0
    try:
        foreground = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        pass
    # Prefer an already visible non-minimized window, otherwise restore the
    # minimized one (largest area among iconic windows has no meaning here).
    matches.sort(key=lambda item: (1 if item[3] else 0, 0 if item[0] == foreground else 1, -item[2]))
    hwnd, text, _area, _iconic = matches[0]
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
    except Exception:
        return None
    for action in (win32gui.BringWindowToTop, win32gui.SetForegroundWindow):
        try:
            action(hwnd)
        except Exception:
            pass
    # Restoring a minimized window has a short animation; wait until it is
    # actually visible/restored before callers capture it.
    for _ in range(25):
        if not win32gui.IsIconic(hwnd) and win32gui.IsWindowVisible(hwnd):
            break
        time.sleep(0.1)
    return int(hwnd), text


def _grab_window_image(hwnd: int, left: int, top: int, right: int, bottom: int):
    """Capture the window itself (PrintWindow) so occluding apps are not seen."""
    from PIL import Image, ImageGrab

    width = max(1, right - left)
    height = max(1, bottom - top)
    try:
        import ctypes
        import win32gui
        import win32ui

        hwnd_dc = win32gui.GetWindowDC(hwnd)
        source_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        memory_dc = source_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(source_dc, width, height)
        memory_dc.SelectObject(bitmap)
        try:
            ok = ctypes.windll.user32.PrintWindow(hwnd, memory_dc.GetSafeHdc(), 2)
            info = bitmap.GetInfo()
            bits = bitmap.GetBitmapBits(True)
            image = Image.frombuffer(
                "RGB",
                (int(info["bmWidth"]), int(info["bmHeight"])),
                bits,
                "raw",
                "BGRX",
                0,
                1,
            ).copy()
            if ok and image.getbbox() is not None:
                return image
        finally:
            try:
                win32gui.DeleteObject(bitmap.GetHandle())
            except Exception:
                pass
            try:
                memory_dc.DeleteDC()
                source_dc.DeleteDC()
                win32gui.ReleaseDC(hwnd, hwnd_dc)
            except Exception:
                pass
    except Exception:
        log.debug("PrintWindow capture failed, using screen grab", exc_info=True)
    return ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)


def capture_window(title: str) -> WindowShot:
    try:
        import win32gui
    except Exception as exc:
        raise VisionError("Для Vision-кликов нужны pywin32 и Pillow.") from exc
    found = find_window(title)
    if found is None:
        raise VisionError(f"Окно «{title}» не найдено.")
    hwnd, window_title = found
    if "dekstor" in window_title.casefold():
        raise VisionError("Vision-клик по собственному окну Dekstor запрещён.")
    if win32gui.IsIconic(hwnd):
        # Try to restore it ourselves instead of failing; a minimized window
        # is a one-click/one-call fix (real alpha.28 test: Discord was minimized
        # and reveal_window used to skip minimized windows by their tiny rect).
        try:
            win32gui.ShowWindow(hwnd, 9)  # SW_RESTORE
            for _ in range(25):
                if not win32gui.IsIconic(hwnd):
                    break
                time.sleep(0.1)
        except Exception:
            pass
    if win32gui.IsIconic(hwnd):
        raise VisionError(f"Окно «{window_title}» свёрнуто — разверните его для Vision-клика.")
    left, top, right, bottom = _window_rect(hwnd)
    if right <= left or bottom <= top:
        raise VisionError(f"Не удалось определить границы окна «{window_title}».")
    try:
        image = _grab_window_image(hwnd, left, top, right, bottom)
    except Exception as exc:
        raise VisionError(f"Не удалось снять окно «{window_title}»: {exc}") from exc
    if image.width < 10 or image.height < 10:
        raise VisionError(f"Окно «{window_title}» слишком маленькое для захвата.")
    target = Path(cache_dir()) / f"dekstor-vision-{int(time.time() * 1000)}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "PNG")
    return WindowShot(
        hwnd=hwnd,
        title=window_title,
        left=left,
        top=top,
        width=image.width,
        height=image.height,
        path=target,
    )


def ocr_available() -> bool:
    try:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language  # noqa: F401
        from winrt.windows.graphics.imaging import BitmapDecoder  # noqa: F401
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream  # noqa: F401

        return bool(OcrEngine.available_recognizer_languages)
    except Exception:
        return False


async def _ocr_words(path: Path) -> list[dict[str, Any]]:
    """Run Windows.Media.Ocr and return word boxes.

    Await directly on the caller's loop: WinRT OCR can deadlock when awaited
    from a nested event loop inside a worker thread (observed with QApplication).
    """
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    data = Path(path).read_bytes()
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(data)
    await writer.store_async()
    await writer.flush_async()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    engine = None
    for tag in ("ru-RU", "en-US"):
        try:
            engine = OcrEngine.try_create_from_language(Language(tag))
        except Exception:
            engine = None
        if engine is not None:
            break
    if engine is None:
        try:
            engine = OcrEngine.try_create_from_user_profile_languages()
        except Exception:
            engine = None
    if engine is None:
        raise VisionError("Windows OCR не поддерживает русский/английский язык.")
    result = await engine.recognize_async(bitmap)
    words: list[dict[str, Any]] = []
    for line in result.lines:
        for word in line.words:
            rect = word.bounding_rect
            words.append(
                {
                    "text": str(word.text),
                    "x": float(rect.x),
                    "y": float(rect.y),
                    "w": float(rect.width),
                    "h": float(rect.height),
                }
            )
    return words


def group_words(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group OCR words into button/label-like rectangles on the same line."""
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda item: (item["y"], item["x"])):
        if not str(word.get("text", "")).strip():
            continue
        target_row = None
        for row in rows:
            ref = row[-1]
            row_height = max(ref["h"], word["h"], 8.0)
            if abs(word["y"] - ref["y"]) <= row_height * 0.65:
                target_row = row
                break
        if target_row is None:
            rows.append([word])
        else:
            target_row.append(word)
    groups: list[dict[str, Any]] = []
    for row in rows:
        row.sort(key=lambda item: item["x"])
        current: list[dict[str, Any]] = []
        for word in row:
            if current:
                prev = current[-1]
                gap = word["x"] - (prev["x"] + prev["w"])
                height = max(prev["h"], word["h"], 8.0)
                if gap > max(14.0, height * 1.1):
                    groups.append(_group_box(current))
                    current = []
            current.append(word)
        if current:
            groups.append(_group_box(current))
    groups.sort(key=lambda item: (item["y"], item["x"]))
    return [group for group in groups if group["text"].strip()]


def _group_box(words: list[dict[str, Any]]) -> dict[str, Any]:
    x = min(item["x"] for item in words)
    y = min(item["y"] for item in words)
    right = max(item["x"] + item["w"] for item in words)
    bottom = max(item["y"] + item["h"] for item in words)
    return {
        "text": " ".join(str(item["text"]) for item in words),
        "x": max(0, int(round(x - 3))),
        "y": max(0, int(round(y - 3))),
        "w": max(1, int(round(right - x + 6))),
        "h": max(1, int(round(bottom - y + 6))),
    }


async def recognize_candidates(path: Path) -> list[OcrCandidate]:
    if not ocr_available():
        return []
    try:
        words = await _ocr_words(path)
    except Exception as exc:
        log.debug("Windows OCR failed: %s", exc)
        return []
    groups = group_words(words)
    return [
        OcrCandidate(mark=index + 1, text=str(item["text"]), x=item["x"], y=item["y"], w=item["w"], h=item["h"])
        for index, item in enumerate(groups)
    ]


def match_ocr(description: str, candidates: list[OcrCandidate]) -> OcrCandidate | None:
    """Only match short, literal labels; positional tasks go to vision.

    A previous version matched a one-letter OCR fragment («х», «о») inside a
    long description like «третья ссылка в результатах поиска».  That clicked
    random close buttons / channel avatars instead of the requested item.
    """
    query = _norm(description)
    if not query:
        return None
    if _POSITIONAL_QUERY.search(query) or len(query.split()) > 4:
        return None
    variants = set(_OCR_ALIASES.get(query, ()))
    variants.add(query)
    query_words = set(query.split())
    best: OcrCandidate | None = None
    best_score = 0.0
    for candidate in candidates:
        text = _norm(candidate.text)
        # Never match a one/two-letter OCR fragment as a "button".
        if len(text) < 3:
            continue
        score = 0.0
        for variant in variants:
            if not variant or len(variant) < 2:
                continue
            if text == variant:
                score = max(score, 1.0)
            elif (
                len(text) >= 4
                and (text in variant or variant in text)
                and (query_words & set(text.split()))
            ):
                score = max(score, 0.94)
            elif len(variant) >= 3:
                score = max(score, SequenceMatcher(None, variant, text).ratio())
        if score > best_score:
            best, best_score = candidate, score
    return best if best is not None and best_score >= 0.82 else None


def _font(size: int = 18):
    from PIL import ImageFont

    try:
        return ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _draw_grid(
    draw, width: int, height: int, cols: int, rows: int, prefix: str, font, *,
    line_color=(35, 120, 220), labels: bool = True,
) -> None:
    for col in range(1, cols):
        gx = width * col // cols
        draw.line([(gx, 0), (gx, height)], fill=line_color, width=1)
    for row in range(1, rows):
        gy = height * row // rows
        draw.line([(0, gy), (width, gy)], fill=line_color, width=1)
    if not labels:
        return
    for row in range(rows):
        for col in range(cols):
            number = row * cols + col + 1
            x = width * col // cols + 3
            y = height * row // rows + 2
            label = f"{prefix}{number}"
            try:
                box = draw.textbbox((x, y), label, font=font)
                draw.rectangle(box, fill=(20, 70, 150))
            except Exception:
                box = (x, y, x + 28, y + 16)
                draw.rectangle(box, fill=(20, 70, 150))
            draw.text((x + 2, y), label, fill="white", font=font)


def _annotate(
    path: Path,
    candidates: list[OcrCandidate],
    output: Path,
    *,
    cols: int = 5,
    rows: int = 4,
    prefix: str = "C",
    max_width: int = 1400,
    labels: bool = True,
) -> tuple[int, int]:
    from PIL import Image, ImageDraw

    image = Image.open(path).convert("RGB")
    scale = min(1.0, max_width / max(1, image.width))
    if scale < 1.0:
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
    draw = ImageDraw.Draw(image)
    width, height = image.size
    font = _font(18)
    _draw_grid(draw, width, height, cols, rows, prefix, font, labels=labels)
    for candidate in candidates:
        x = int(candidate.x * scale)
        y = int(candidate.y * scale)
        w = max(2, int(candidate.w * scale))
        h = max(2, int(candidate.h * scale))
        draw.rectangle([x, y, x + w, y + h], outline=(255, 45, 60), width=3)
        label = str(candidate.mark)
        try:
            box = draw.textbbox((x, max(0, y - 22)), label, font=font)
            draw.rectangle(box, fill=(255, 45, 60))
        except Exception:
            box = (x, max(0, y - 20), x + 20, y)
            draw.rectangle(box, fill=(255, 45, 60))
        draw.text((x + 6, max(0, y - 22)), label, fill="white", font=font)
    image.save(output, "PNG")
    return width, height


def _extract_json_objects(raw: str) -> list[dict[str, Any]]:
    """Find JSON objects even if a thinking model wrapped them in prose."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            break
        try:
            value, end = decoder.raw_decode(text[start:])
        except ValueError:
            index = start + 1
            continue
        if isinstance(value, dict):
            objects.append(value)
        index = start + max(1, end)
    return objects


def parse_vision_choice(raw: str) -> dict[str, Any]:
    """Parse the vision model's JSON choice: mark, normalized x/y, or found=false."""
    objects = _extract_json_objects(raw)
    relevant = [
        obj for obj in objects
        if any(key in obj for key in ("mark", "id", "cell", "subcell", "x", "y", "found"))
    ]
    if not relevant:
        raise VisionError(f"Vision-модель вернула не JSON: {raw[:400]}")
    data = relevant[-1]
    if not isinstance(data, dict):
        raise VisionError("Vision-модель вернула не объект.")
    if data.get("found") is False:
        return {"found": False}
    mark = data.get("mark", data.get("id"))
    if mark is not None:
        try:
            return {"found": True, "mark": int(mark)}
        except (TypeError, ValueError):
            pass
    for key in ("cell", "subcell"):
        if data.get(key) is not None:
            try:
                return {"found": True, key: int(data[key])}
            except (TypeError, ValueError):
                match = re.search(r"\d+", str(data[key]))
                if match:
                    return {"found": True, key: int(match.group(0))}
                continue
    if data.get("x") is not None and data.get("y") is not None:
        try:
            x = float(data["x"])
            y = float(data["y"])
        except (TypeError, ValueError) as exc:
            raise VisionError("Vision-модель вернула некорректные координаты.") from exc
        return {"found": True, "x": x, "y": y}
    raise VisionError("Vision-модель не вернула mark, x/y или found=false.")


def _refine_point(path: Path, left: int, top: int, right: int, bottom: int) -> tuple[int, int] | None:
    """Snap a coarse cell to the visible icon inside it (centroid of non-background pixels)."""
    from PIL import Image

    left = max(0, int(left))
    top = max(0, int(top))
    right = min(int(right), 100000)
    bottom = min(int(bottom), 100000)
    if right - left < 3 or bottom - top < 3:
        return None
    try:
        image = Image.open(path).convert("RGB")
        right = min(right, image.width)
        bottom = min(bottom, image.height)
        region = image.crop((left, top, right, bottom))
    except Exception:
        return None
    width, height = region.size
    pixels = list(region.getdata())
    if not pixels:
        return None
    # Dominant colour is the background for buttons/icons on a flat surface.
    from collections import Counter

    background = Counter(pixels).most_common(1)[0][0]
    points: list[tuple[int, int]] = []
    for index, color in enumerate(pixels):
        if max(abs(color[0] - background[0]), abs(color[1] - background[1]), abs(color[2] - background[2])) > 36:
            points.append((index % width, index // width))
    if len(points) < 6 or len(points) > int(width * height * 0.72):
        return None
    mean_x = sum(point[0] for point in points) / len(points)
    mean_y = sum(point[1] for point in points) / len(points)
    return left + int(round(mean_x)), top + int(round(mean_y))


def _vision_prompt(
    description: str,
    title: str,
    candidates: list[OcrCandidate],
    width: int,
    height: int,
    *,
    cols: int = 5,
    rows: int = 4,
    prefix: str = "C",
    stage: str = "coarse",
) -> str:
    labels = "; ".join(f"{cand.mark}={cand.text}" for cand in candidates[:40]) or "нет распознанного текста"
    if stage == "position":
        return (
            f"На изображении окно «{title}» ({width}×{height}) с тонкой синей сеткой 5×4 "
            "только для оценки координат; меток и рамок нет.\n"
            f"Найди элемент по описанию: «{description}».\n"
            "Если просят «третью ссылку», «первое видео» и т.п. — посчитай видимые элементы "
            "в естественном порядке (сверху вниз, слева направо) и найди соответствующий.\n"
            "Не пиши рассуждений. Ответь ТОЛЬКО одним JSON без markdown:\n"
            '{"x": 0.0..1.0, "y": 0.0..1.0} — центр нужного элемента относительно всего окна;\n'
            '{"found": false} — если элемента не видно.\n'
            "Не используй mark/cell и не выбирай номер ячейки как номер элемента."
        )
    if stage == "coarse":
        return (
            "Ты — визуальный оператор Windows. На изображении окно "
            f"«{title}» ({width}×{height}). Вокруг распознанного OCR-текста нарисованы красные "
            f"рамки с номерами; поверх нанесена синяя сетка {cols}×{rows} с метками {prefix}1…{prefix}{cols * rows}.\n"
            f"Найди элемент по описанию: «{description}».\n"
            f"OCR-элементы: {labels}.\n"
            "Не пиши рассуждений, Thinking Process или пояснений. Ответь ТОЛЬКО одним JSON без markdown:\n"
            '{"mark": N} — если элемент в красной рамке N;\n'
            f'{{"cell": N}} — если это иконка/кнопка без рамки: выбери синюю ячейку {prefix}N, в которой она находится;\n'
            '{"x": 0.0..1.0, "y": 0.0..1.0} — только если точно знаешь центр;\n'
            '{"found": false} — если элемента не видно.\n'
            "Если просят «третью ссылку», «первое видео» и т.п. — посчитай видимые элементы "
            "в естественном порядке (сверху вниз, слева направо) и выбери соответствующий; "
            "не путай номер с номером ячейки.\n"
            "Не выбирай похожий элемент наугад; если не уверен — found=false."
        )
    return (
        f"Это увеличенный фрагмент окна «{title}» ({width}×{height}). На нём синяя сетка {cols}×{rows} "
        f"с метками {prefix}1…{prefix}{cols * rows}. Найди увеличенный элемент: «{description}».\n"
        "Ответь ТОЛЬКО одним JSON без markdown и без рассуждений:\n"
        f'{{"subcell": N}} — ячейка {prefix}N, в которой находится центр элемента;\n'
        '{"x": 0.0..1.0, "y": 0.0..1.0} — если точно знаешь центр внутри фрагмента;\n'
        '{"found": false} — если элемента в этом фрагменте нет.'
    )


class VisionOperatorService:
    def __init__(
        self,
        config_provider: Callable[[], Any],
        ollama_client=None,
        uia: UIAutomationService | None = None,
    ) -> None:
        self.config_provider = config_provider
        self.ollama = ollama_client
        self.uia = uia or UIAutomationService()

    def _vision_model(self) -> str:
        config = self.config_provider()
        model = str(getattr(config.ai, "ollama_vision_model", "") or "").strip()
        if not model:
            model = str(getattr(config.ai, "ollama_model", "") or "").strip()
        if not model:
            raise VisionError("Vision-модель Ollama не выбрана. Настройки → ИИ → Ollama → Vision-модель.")
        return model

    async def ocr_window(self, window: str = "", *, limit: int = 40) -> str:
        window = (window or "").strip()
        if not window:
            try:
                window = self.uia.active_window_title()
            except Exception:
                window = ""
        if not window:
            raise VisionError("Не удалось определить окно для OCR.")
        shot = await asyncio.to_thread(capture_window, window)
        try:
            candidates = await recognize_candidates(shot.path)
            if not candidates:
                if not ocr_available():
                    return "Windows OCR недоступен; OCR-элементы не распознаны."
                return f"В окне «{shot.title}» OCR не нашёл текст."
            lines = [f"Окно «{shot.title}»; OCR-элементы:"]
            lines.extend(
                f"{cand.mark}. «{cand.text}»"
                for cand in candidates[:max(1, limit)]
            )
            return "\n".join(lines)
        finally:
            try:
                shot.path.unlink(missing_ok=True)
            except OSError:
                pass

    async def click(self, description: str, window: str = "", confirm: ConfirmCallback | None = None) -> str:
        description = (description or "").strip()
        if not description:
            raise VisionError("Не указано, какой элемент нажать.")
        window = (window or "").strip()
        if not window:
            try:
                window = self.uia.active_window_title()
            except Exception:
                window = ""
        if not window:
            raise VisionError("Не удалось определить окно для Vision-клика.")
        shot = await asyncio.to_thread(capture_window, window)
        temporary: list[Path] = []
        try:
            candidates = await recognize_candidates(shot.path)
            positional = bool(_POSITIONAL_QUERY.search(_norm(description)))
            # For "первое видео"/"третья ссылка" an OCR mark is often a logo,
            # a letter or a header.  Give the model only the spatial grid.
            coarse_candidates = [] if positional else candidates
            chosen: OcrCandidate | None = None if positional else match_ocr(description, candidates)
            choice_source = "OCR" if chosen else ""
            target_x = target_y = 0

            if chosen is not None:
                target_x, target_y = chosen.center
            elif positional:
                # Ordinal/link/video requests need visual counting.  Numbered
                # cells caused the model to map "третья" to "C3"; use only
                # coordinate grid lines and normalized x/y.
                if self.ollama is None:
                    raise VisionError("Локальная vision-модель Ollama недоступна.")
                marked = shot.path.with_name(shot.path.stem + "-P.png")
                temporary.append(marked)
                width, height = await asyncio.to_thread(
                    _annotate, shot.path, [], marked,
                    cols=5, rows=4, prefix="", labels=False,
                )
                prompt = _vision_prompt(
                    description, shot.title, [], width, height, stage="position",
                )
                parsed = await self._ask_vision(marked, prompt)
                if parsed.get("found") is False:
                    raise VisionError(
                        f"Vision-модель не нашла «{description}» в окне «{shot.title}»."
                    )
                if parsed.get("x") is None or parsed.get("y") is None:
                    raise VisionError("Vision-модель не вернула координаты для позиционного запроса.")
                nx, ny = float(parsed["x"]), float(parsed["y"])
                if not (0.0 <= nx <= 1.0001 and 0.0 <= ny <= 1.0001):
                    raise VisionError(f"Vision-модель вернула координаты вне окна: {nx}, {ny}")
                target_x = int(round(nx * shot.width))
                target_y = int(round(ny * shot.height))
                choice_source = "Vision coords"
                # Snap to the nearest OCR label (result title/button) if close;
                # otherwise refine around the predicted point by pixel centroid.
                snap = max(55, int(0.12 * max(shot.width, shot.height)))
                nearest = min(
                    candidates,
                    key=lambda cand: (cand.center[0] - target_x) ** 2 + (cand.center[1] - target_y) ** 2,
                    default=None,
                )
                if nearest is not None:
                    distance = ((nearest.center[0] - target_x) ** 2 + (nearest.center[1] - target_y) ** 2) ** 0.5
                    if distance <= snap:
                        target_x, target_y = nearest.center
                        choice_source = f"Vision coords → {nearest.label()}"
                    else:
                        refined = _refine_point(
                            shot.path,
                            max(0, target_x - 30), max(0, target_y - 30),
                            min(shot.width, target_x + 30), min(shot.height, target_y + 30),
                        )
                        if refined is not None:
                            target_x, target_y = refined
                            choice_source = "Vision coords + icon centroid"
                else:
                    refined = _refine_point(
                        shot.path,
                        max(0, target_x - 30), max(0, target_y - 30),
                        min(shot.width, target_x + 30), min(shot.height, target_y + 30),
                    )
                    if refined is not None:
                        target_x, target_y = refined
                        choice_source = "Vision coords + icon centroid"
            else:
                if self.ollama is None:
                    raise VisionError("Локальная vision-модель Ollama недоступна.")
                coarse_cols, coarse_rows = 5, 4
                marked = shot.path.with_name(shot.path.stem + "-C.png")
                temporary.append(marked)
                width, height = await asyncio.to_thread(
                    _annotate, shot.path, coarse_candidates, marked,
                    cols=coarse_cols, rows=coarse_rows, prefix="C",
                )
                prompt = _vision_prompt(
                    description, shot.title, coarse_candidates, width, height,
                    cols=coarse_cols, rows=coarse_rows, prefix="C", stage="coarse",
                )
                parsed = await self._ask_vision(marked, prompt)
                if parsed.get("found") is False:
                    raise VisionError(
                        f"Vision-модель не нашла «{description}» в окне «{shot.title}». "
                        "Можно описать элемент точнее или использовать горячие клавиши."
                    )
                if parsed.get("mark") is not None:
                    mark = int(parsed["mark"])
                    candidate = next((item for item in coarse_candidates if item.mark == mark), None)
                    if candidate is None:
                        raise VisionError(f"Vision-модель выбрала неизвестную метку №{mark}.")
                    chosen = candidate
                    choice_source = "Vision mark"
                    target_x, target_y = candidate.center
                elif parsed.get("cell") is not None:
                    cell = int(parsed["cell"])
                    total = coarse_cols * coarse_rows
                    if not 1 <= cell <= total:
                        raise VisionError(f"Vision-модель выбрала неизвестную ячейку C{cell}.")
                    row = (cell - 1) // coarse_cols
                    col = (cell - 1) % coarse_cols
                    left = int(round(shot.width * col / coarse_cols))
                    right = int(round(shot.width * (col + 1) / coarse_cols))
                    top = int(round(shot.height * row / coarse_rows))
                    bottom = int(round(shot.height * (row + 1) / coarse_rows))
                    if right - left < 8 or bottom - top < 8:
                        raise VisionError("Слишком маленькая область для уточнения Vision.")
                    from PIL import Image

                    crop_path = shot.path.with_name(shot.path.stem + "-crop.png")
                    temporary.append(crop_path)
                    crop_image = Image.open(shot.path).convert("RGB").crop((left, top, right, bottom))
                    # Upscale the cell so the icon is large enough for the
                    # vision model and the fine-grid labels stay readable.
                    crop_image = crop_image.resize(
                        (max(1, crop_image.width * 5), max(1, crop_image.height * 5)),
                        Image.Resampling.LANCZOS,
                    )
                    crop_image.save(crop_path)
                    fine_cols, fine_rows = 8, 6
                    fine_marked = shot.path.with_name(shot.path.stem + "-S.png")
                    temporary.append(fine_marked)
                    fw, fh = await asyncio.to_thread(
                        _annotate, crop_path, [], fine_marked,
                        cols=fine_cols, rows=fine_rows, prefix="S", max_width=760,
                    )
                    fine_prompt = _vision_prompt(
                        description, shot.title, [], fw, fh,
                        cols=fine_cols, rows=fine_rows, prefix="S", stage="fine",
                    )
                    fine = await self._ask_vision(fine_marked, fine_prompt)
                    if fine.get("found") is False:
                        raise VisionError(
                            f"Vision-модель не нашла «{description}» в выбранной области. Попробуйте описать точнее."
                        )
                    crop_w = right - left
                    crop_h = bottom - top
                    if fine.get("subcell") is not None:
                        sub = int(fine["subcell"])
                        if not 1 <= sub <= fine_cols * fine_rows:
                            raise VisionError(f"Vision-модель выбрала неизвестную подъячейку S{sub}.")
                        srow = (sub - 1) // fine_cols
                        scol = (sub - 1) % fine_cols
                        sub_left = left + scol * crop_w / fine_cols
                        sub_right = left + (scol + 1) * crop_w / fine_cols
                        sub_top = top + srow * crop_h / fine_rows
                        sub_bottom = top + (srow + 1) * crop_h / fine_rows
                        refined = _refine_point(shot.path, int(sub_left), int(sub_top), int(sub_right), int(sub_bottom))
                        if refined is not None:
                            target_x, target_y = refined
                        else:
                            target_x = int(round((sub_left + sub_right) / 2))
                            target_y = int(round((sub_top + sub_bottom) / 2))
                        choice_source = f"Vision C{cell} → S{sub}" + (" + icon centroid" if refined else "")
                    elif fine.get("x") is not None and fine.get("y") is not None:
                        nx, ny = float(fine["x"]), float(fine["y"])
                        if not (0.0 <= nx <= 1.0001 and 0.0 <= ny <= 1.0001):
                            raise VisionError("Vision-модель вернула координаты вне фрагмента.")
                        target_x = int(round(left + nx * crop_w))
                        target_y = int(round(top + ny * crop_h))
                        choice_source = f"Vision C{cell} → coords"
                    else:
                        raise VisionError("Vision-модель не выбрала подъячейку во фрагменте.")
                elif parsed.get("x") is not None and parsed.get("y") is not None:
                    nx, ny = float(parsed["x"]), float(parsed["y"])
                    if nx < 0 or ny < 0 or nx > 1.0001 or ny > 1.0001:
                        raise VisionError(f"Vision-модель вернула координаты вне окна: {nx}, {ny}")
                    # Normalized coordinates refer to the same fractions in the
                    # original (unresized) window image.
                    target_x = int(round(nx * shot.width))
                    target_y = int(round(ny * shot.height))
                    choice_source = "Vision coords"
                else:
                    raise VisionError("Vision-модель не вернула ячейку или координаты.")

            if not (0 <= target_x < shot.width and 0 <= target_y < shot.height):
                raise VisionError("Выбранная точка вне окна — клик отменён.")
            screen_x = shot.left + target_x
            screen_y = shot.top + target_y
            selected = chosen.label() if chosen is not None else description
            # Routine Vision clicks run immediately; only descriptions that
            # can close/change the computer session ask for confirmation.
            if confirm is not None and is_disruptive_action(description):
                ok = await confirm(
                    "Vision: подтвердите опасное действие",
                    f"Окно: {shot.title}\nКоманда: «{description}»\n"
                    f"Выбрано: {selected} ({choice_source})\n"
                    f"Точка в окне: {target_x}×{target_y}\n\n"
                    "Скриншот обработан локально и в облако не отправляется.\n"
                    "Подтвердить клик?",
                )
                if not ok:
                    return "Пользователь отменил Vision-клик."
            await asyncio.to_thread(self._perform_click, shot, screen_x, screen_y)
            self._record_click(description, selected, choice_source, shot.title)
            return f"Vision: нажал «{description}» ({selected}) в окне «{shot.title}»."
        finally:
            for path in [shot.path, *temporary]:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    async def _ask_vision(self, image_path: Path, prompt: str) -> dict[str, Any]:
        image_data = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        messages = [
            {"role": "system", "content": "Отвечай строго одним JSON-объектом. Не пиши рассуждений."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image_data}},
                ],
            },
        ]
        log.info("Vision request: model=%s image=%s", self._vision_model(), Path(image_path).name)
        raw = await self.ollama.complete(messages, model=self._vision_model(), max_tokens=1600)
        log.info("Vision raw response: %s", (raw or "")[:2000].replace("\n", " "))
        return parse_vision_choice(raw)

    def _record_click(self, description: str, selected: str, source: str, title: str) -> None:
        # Subclasses/tests may override; logging contains no screenshot data.
        log.info("Vision click: description=%r selected=%r source=%s window=%r", description, selected, source, title)

    def _perform_click(self, shot: WindowShot, screen_x: int, screen_y: int) -> None:
        import time

        import pyautogui
        import win32gui

        # Use plain Win32 activation in the worker thread; UI Automation can
        # stall while a Qt dialog is closing.
        try:
            if win32gui.IsIconic(shot.hwnd):
                win32gui.ShowWindow(shot.hwnd, 9)
            win32gui.SetForegroundWindow(shot.hwnd)
        except Exception:
            log.debug("SetForegroundWindow before Vision click failed", exc_info=True)
        time.sleep(0.25)
        foreground = win32gui.GetForegroundWindow()
        foreground_title = str(win32gui.GetWindowText(foreground) or "")
        if foreground != shot.hwnd and shot.title.casefold() not in foreground_title.casefold():
            raise VisionError(
                f"Не удалось активировать окно «{shot.title}» (сейчас в фокусе «{foreground_title or '?'}»). "
                "Клик отменён, чтобы не попасть в другое окно."
            )
        # Re-check geometry in case the window moved while the confirmation was open.
        left, top, right, bottom = _window_rect(shot.hwnd)
        if not (left <= screen_x < right and top <= screen_y < bottom):
            raise VisionError("Окно переместилось — координаты клика устарели. Повторите команду.")
        try:
            from ...operator.desktop_input import send_click

            send_click(screen_x, screen_y)
        except Exception as exc:
            raise VisionError(f"Не удалось кликнуть: {exc}") from exc
