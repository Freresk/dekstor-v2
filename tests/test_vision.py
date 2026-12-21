from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

from dekstor_v2.integrations.system import vision
from dekstor_v2.integrations.system.vision import (
    OcrCandidate,
    VisionOperatorService,
    group_words,
    match_ocr,
    parse_vision_choice,
)


def test_parse_vision_choice_and_ocr_matching():
    assert parse_vision_choice('{"mark": 3}') == {"found": True, "mark": 3}
    assert parse_vision_choice('```json\n{"x":0.5,"y":0.25}\n```') == {"found": True, "x": 0.5, "y": 0.25}
    assert parse_vision_choice('{"found": false}') == {"found": False}
    assert parse_vision_choice('{"cell": "C16"}') == {"found": True, "cell": 16}
    assert parse_vision_choice('Thinking...\n{"subcell": 7}\n') == {"found": True, "subcell": 7}
    candidates = group_words(
        [
            {"text": "Нравится", "x": 100, "y": 50, "w": 80, "h": 24},
            {"text": "Поделиться", "x": 220, "y": 50, "w": 100, "h": 24},
        ]
    )
    assert len(candidates) == 2
    cands = [
        OcrCandidate(1, "Нравится", 100, 50, 80, 24),
        OcrCandidate(2, "Поделиться", 220, 50, 100, 24),
    ]
    assert match_ocr("лайк", cands).text == "Нравится"
    assert match_ocr("отмена", cands) is None
    noisy = [
        OcrCandidate(1, "х", 1, 1, 20, 20),
        OcrCandidate(2, "о", 1, 1, 20, 20),
        OcrCandidate(3, "Нравится", 100, 50, 80, 24),
    ]
    assert match_ocr("третья ссылка в результатах поиска", noisy) is None
    assert match_ocr("первое видео в ленте / первая миниатюра видео", noisy) is None
    assert match_ocr("следующее видео", noisy) is None
    assert match_ocr("лайк", noisy).text == "Нравится"
    # "пятнадцать" is a quantity, not an ordinal, and must still match OCR.
    exact = [OcrCandidate(1, "пятнадцать рецептов бухла", 10, 10, 200, 30)]
    assert match_ocr("пятнадцать рецептов бухла", exact).text == "пятнадцать рецептов бухла"


def test_refine_point_finds_icon_centroid(tmp_path):
    image = Image.new("RGB", (100, 100), (25, 25, 25))
    draw = ImageDraw.Draw(image)
    draw.rectangle([10, 20, 15, 25], fill=(240, 240, 240))
    path = tmp_path / "icon.png"
    image.save(path)
    x, y = vision._refine_point(path, 0, 0, 40, 40)
    assert 10 <= x <= 16 and 19 <= y <= 27


def test_windows_ocr_reads_russian_text(tmp_path):
    if not vision.ocr_available():
        import pytest

        pytest.skip("Windows OCR is not available")
    image = Image.new("RGB", (700, 200), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 40)
    except Exception:
        font = ImageFont.load_default()
    draw.text((20, 20), "Сохранить   Отмена", fill="black", font=font)
    path = tmp_path / "ocr.png"
    image.save(path)
    candidates = asyncio.run(vision.recognize_candidates(path))
    text = " ".join(candidate.text for candidate in candidates).casefold()
    assert "сохранить" in text or "отмена" in text


def test_vision_click_runs_routine_ocr_match_without_confirmation(tmp_path, monkeypatch):
    path = tmp_path / "window.png"
    Image.new("RGB", (400, 300), "white").save(path)
    shot = vision.WindowShot(hwnd=1, title="YouTube", left=100, top=50, width=400, height=300, path=path)
    candidate = OcrCandidate(1, "Нравится", 210, 100, 80, 30)

    monkeypatch.setattr(vision, "capture_window", lambda title: shot)

    async def candidates(_path):
        return [candidate]

    monkeypatch.setattr(vision, "recognize_candidates", candidates)
    clicked = []
    service = VisionOperatorService(lambda: SimpleNamespace(ai=SimpleNamespace(ollama_vision_model="gemma4:e2b")))
    monkeypatch.setattr(service, "_perform_click", lambda shot, x, y: clicked.append((shot.title, x, y)))

    confirmations = []

    async def confirm(title, text):
        confirmations.append(text)
        return True

    result = asyncio.run(service.click("лайк", "YouTube", confirm))
    assert "Нравится" in result
    assert clicked == [("YouTube", 350, 165)]
    assert confirmations == []
    assert not path.exists()


def test_vision_click_confirms_disruptive_description(tmp_path, monkeypatch):
    path = tmp_path / "window.png"
    Image.new("RGB", (400, 300), "white").save(path)
    shot = vision.WindowShot(hwnd=1, title="Window", left=100, top=50, width=400, height=300, path=path)
    candidate = OcrCandidate(1, "Закрыть", 210, 100, 80, 30)
    monkeypatch.setattr(vision, "capture_window", lambda title: shot)

    async def candidates(_path):
        return [candidate]

    monkeypatch.setattr(vision, "recognize_candidates", candidates)
    clicked = []
    service = VisionOperatorService(lambda: SimpleNamespace(ai=SimpleNamespace(ollama_vision_model="gemma4:e2b")))
    monkeypatch.setattr(service, "_perform_click", lambda shot, x, y: clicked.append((x, y)))
    confirmations = []

    async def deny(title, text):
        confirmations.append(text)
        return False

    result = asyncio.run(service.click("закрыть окно", "Window", deny))
    assert confirmations and "Закрыть" in confirmations[0]
    assert clicked == []
    assert "отменил" in result


def test_positional_vision_ignores_ocr_marks(tmp_path, monkeypatch):
    path = tmp_path / "window.png"
    Image.new("RGB", (500, 400), "white").save(path)
    shot = vision.WindowShot(hwnd=1, title="YouTube", left=100, top=50, width=500, height=400, path=path)
    monkeypatch.setattr(vision, "capture_window", lambda title: shot)

    async def candidates(_path):
        return [
            OcrCandidate(1, "х", 10, 10, 20, 20),
            OcrCandidate(2, "YouTube", 50, 30, 120, 30),
        ]

    monkeypatch.setattr(vision, "recognize_candidates", candidates)
    seen_candidates = []

    def annotate(src, cands, out, **kwargs):
        seen_candidates.append(list(cands))
        Image.new("RGB", (500, 400), "white").save(out)
        return 500, 400

    monkeypatch.setattr(vision, "_annotate", annotate)

    class FakeOllama:
        def __init__(self):
            self.responses = ['{"x": 0.5, "y": 0.75}']

        async def complete(self, messages, model=None, max_tokens=500):
            return self.responses.pop(0)

    service = VisionOperatorService(
        lambda: SimpleNamespace(ai=SimpleNamespace(ollama_vision_model="gemma4:e2b")),
        ollama_client=FakeOllama(),
    )
    clicked = []
    monkeypatch.setattr(service, "_perform_click", lambda shot, x, y: clicked.append((x, y)))

    async def confirm(title, text):
        return True

    result = asyncio.run(service.click("первое видео в ленте", "YouTube", confirm))
    assert clicked
    assert seen_candidates == [[]]  # positional request uses coordinate grid, no OCR marks
    assert "Vision" in result


def test_vision_click_uses_vision_coordinates(tmp_path, monkeypatch):
    path = tmp_path / "window.png"
    Image.new("RGB", (400, 300), "white").save(path)
    shot = vision.WindowShot(hwnd=1, title="YouTube", left=100, top=50, width=400, height=300, path=path)
    monkeypatch.setattr(vision, "capture_window", lambda title: shot)

    async def candidates(_path):
        return []

    monkeypatch.setattr(vision, "recognize_candidates", candidates)

    def annotate(src, cands, out, **kwargs):
        Image.new("RGB", (400, 300), "white").save(out)
        return 400, 300

    monkeypatch.setattr(vision, "_annotate", annotate)

    class FakeOllama:
        async def complete(self, messages, model=None, max_tokens=500):
            assert model == "gemma4:e2b"
            assert any(isinstance(message.get("content"), list) for message in messages)
            return '{"x":0.5,"y":0.25,"reason":"heart icon"}'

    service = VisionOperatorService(
        lambda: SimpleNamespace(ai=SimpleNamespace(ollama_vision_model="gemma4:e2b")),
        ollama_client=FakeOllama(),
    )
    clicked = []
    monkeypatch.setattr(service, "_perform_click", lambda shot, x, y: clicked.append((x, y)))

    async def confirm(title, text):
        return True

    result = asyncio.run(service.click("лайк", "YouTube", confirm))
    assert clicked == [(300, 125)]
    assert "Vision" in result
