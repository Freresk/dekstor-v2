"""Рендер изображений кода (скриншоты листингов) для отчёта."""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "lab2_variant1"
OUT = ROOT / "report_assets"
OUT.mkdir(exist_ok=True)

SCALE = 2
WIDTH = 980 * SCALE
HEADER_HEIGHT = 46 * SCALE
LINE_HEIGHT = 27 * SCALE
CODE_TOP = HEADER_HEIGHT + 16 * SCALE
CODE_LEFT = 82 * SCALE
LINENO_RIGHT = 58 * SCALE
BOTTOM_PAD = 18 * SCALE
RADIUS = 10 * SCALE

COLORS = {
    "text": "#1f2328",
    "keyword": "#800081",
    "type": "#0057ae",
    "string": "#c00000",
    "comment": "#008000",
    "number": "#098658",
    "preproc": "#7a1fa2",
    "lineno": "#9aa0a6",
    "header_bg": "#f1f3f5",
    "border": "#c9ced6",
    "header_text": "#1f2328",
    "badge": "#6b7280",
    "accent": "#2563eb",
    "white": "#ffffff",
}

KEYWORDS = {
    "class", "public", "private", "protected", "slots", "explicit", "void",
    "const", "if", "else", "return", "nullptr", "true", "false", "new",
    "this", "int", "char", "for", "auto", "using", "namespace", "virtual",
    "override", "static", "bool", "signals", "emit",
}
TYPES = {
    "QWidget", "QLabel", "QLineEdit", "QPushButton", "QHBoxLayout",
    "QVBoxLayout", "QMessageBox", "QApplication", "QString", "Widget", "Qt",
}
MACROS = {"Q_OBJECT", "QStringLiteral"}

PRO_VARS = {
    "QT", "CONFIG", "TEMPLATE", "TARGET", "SOURCES", "HEADERS", "msvc",
    "QMAKE_CXXFLAGS",
}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = Path(r"C:\Windows\Fonts\consolab.ttf" if bold else r"C:\Windows\Fonts\consola.ttf")
    return ImageFont.truetype(str(path), size * SCALE)


FONT_CODE = font(20)
FONT_LINE = font(18)
FONT_HEADER = font(18, bold=True)
FONT_BADGE = font(14)


def cpp_tokens(line: str):
    tokens = []
    i = 0
    n = len(line)
    while i < n:
        if line.startswith("//", i):
            tokens.append((line[i:], "comment"))
            break
        ch = line[i]
        if ch == '"':
            j = i + 1
            while j < n:
                if line[j] == "\\":
                    j += 2
                    continue
                if line[j] == '"':
                    j += 1
                    break
                j += 1
            tokens.append((line[i:j], "string"))
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (line[j].isalnum() or line[j] == "_"):
                j += 1
            word = line[i:j]
            if word in KEYWORDS:
                kind = "keyword"
            elif word in TYPES:
                kind = "type"
            elif word in MACROS:
                kind = "keyword"
            else:
                kind = "text"
            tokens.append((word, kind))
            i = j
            continue
        if ch.isdigit():
            j = i + 1
            while j < n and line[j].isdigit():
                j += 1
            tokens.append((line[i:j], "number"))
            i = j
            continue
        tokens.append((ch, "text"))
        i += 1
    return tokens


def pro_tokens(line: str):
    if line.lstrip().startswith("#"):
        return [(line, "comment")]
    tokens = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] == "#":
            tokens.append((line[i:], "comment"))
            break
        if line[i].isalpha() or line[i] == "_":
            j = i + 1
            while j < n and (line[j].isalnum() or line[j] == "_"):
                j += 1
            word = line[i:j]
            tokens.append((word, "type" if word in PRO_VARS else "text"))
            i = j
            continue
        tokens.append((line[i], "text"))
        i += 1
    return tokens


def draw_tokens(draw: ImageDraw.ImageDraw, x: int, baseline: int, tokens):
    for text, kind in tokens:
        color = COLORS[kind]
        draw.text((x, baseline), text, font=FONT_CODE, fill=color, anchor="ls")
        x += int(draw.textlength(text, font=FONT_CODE))


def render(lines: list[str], line_start: int, title: str, badge: str,
           path: Path, tokenizer):
    height = CODE_TOP + len(lines) * LINE_HEIGHT + BOTTOM_PAD
    image = Image.new("RGB", (WIDTH, height), COLORS["white"])
    draw = ImageDraw.Draw(image)

    # Внешняя рамка
    draw.rounded_rectangle(
        (1, 1, WIDTH - 2, height - 2),
        radius=RADIUS,
        outline=COLORS["border"],
        width=1 * SCALE,
        fill=COLORS["white"],
    )

    # Шапка
    draw.rounded_rectangle(
        (1, 1, WIDTH - 2, HEADER_HEIGHT + RADIUS),
        radius=RADIUS,
        fill=COLORS["header_bg"],
    )
    draw.rectangle((1, HEADER_HEIGHT, WIDTH - 2, HEADER_HEIGHT + RADIUS),
                   fill=COLORS["white"])
    draw.rectangle((1, HEADER_HEIGHT - 1 * SCALE, WIDTH - 2, HEADER_HEIGHT),
                   fill=COLORS["border"])
    draw.rectangle((1, 1, 5 * SCALE, HEADER_HEIGHT), fill=COLORS["accent"])

    header_baseline = HEADER_HEIGHT // 2 + 6 * SCALE
    draw.text((18 * SCALE, header_baseline), title, font=FONT_HEADER,
              fill=COLORS["header_text"], anchor="ls")
    draw.text((WIDTH - 18 * SCALE, header_baseline), badge, font=FONT_BADGE,
              fill=COLORS["badge"], anchor="rs")

    ascent, descent = FONT_CODE.getmetrics()
    for index, line in enumerate(lines):
        line_no = line_start + index
        top = CODE_TOP + index * LINE_HEIGHT
        baseline = top + (LINE_HEIGHT - (ascent + descent)) // 2 + ascent

        draw.text((LINENO_RIGHT, baseline - 2 * SCALE), str(line_no),
                  font=FONT_LINE, fill=COLORS["lineno"], anchor="rs")

        tokens = tokenizer(line.rstrip())
        draw_tokens(draw, CODE_LEFT, baseline, tokens)

    image.save(path, optimize=True)
    print(f"{path.name}: {image.width}x{image.height}, lines {line_start}-{line_start + len(lines) - 1}")


def main():
    widget_h = (SRC / "widget.h").read_text(encoding="utf-8").splitlines()
    render(widget_h, 1, "widget.h", "C++", OUT / "code_widget_h.png", cpp_tokens)

    widget_cpp = (SRC / "widget.cpp").read_text(encoding="utf-8").splitlines()
    chunks = [(1, 31), (32, 61), (62, len(widget_cpp))]
    for number, (start, end) in enumerate(chunks, 1):
        render(
            widget_cpp[start - 1:end],
            start,
            f"widget.cpp — часть {number} из {len(chunks)}",
            "C++",
            OUT / f"code_widget_cpp_{number}.png",
            cpp_tokens,
        )

    main_cpp = (SRC / "main.cpp").read_text(encoding="utf-8").splitlines()
    render(main_cpp, 1, "main.cpp", "C++", OUT / "code_main_cpp.png", cpp_tokens)

    pro = (SRC / "lab2_variant1.pro").read_text(encoding="utf-8").splitlines()
    render(pro, 1, "lab2_variant1.pro", "qmake", OUT / "code_pro.png", pro_tokens)


if __name__ == "__main__":
    main()
