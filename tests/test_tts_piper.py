from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from dekstor_v2.voice.tts import TTSService


def test_piper_local_voice_synthesizes(tmp_path, monkeypatch, qtbot):
    repo = Path(__file__).resolve().parents[1]
    voice = repo / "installer" / "payload" / "piper" / "voices" / "ru_RU-dmitri-medium.onnx"
    if not voice.is_file():
        pytest.skip("Piper voice payload is not available in this checkout")
    import dekstor_v2.voice.tts as tts_module

    monkeypatch.setattr(tts_module, "cache_dir", lambda: tmp_path)
    config = SimpleNamespace(
        voice=SimpleNamespace(
            tts_enabled=True, tts_engine="piper", tts_gender="female",
            tts_voice="ru_RU-dmitri-medium", tts_rate=0, tts_volume=1.0,
            tts_pitch=0, custom_phrases={}, piper_exe="", piper_model="",
        )
    )
    service = TTSService(lambda: config)
    seen = []
    service.engine_used.connect(lambda engine, used: seen.append((engine, used)))
    service._speak_blocking("Проверка локального голоса Piper.", "ru_RU-dmitri-medium", "piper", True)
    assert seen == [("piper", "ru_RU-dmitri-medium")]
    assert list(tmp_path.glob("dekstor-piper-*.wav"))
