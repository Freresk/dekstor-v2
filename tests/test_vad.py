from __future__ import annotations

import wave
from pathlib import Path

import pytest

from dekstor_v2.voice.vad import SileroVad


def test_silero_vad_detects_speech(tmp_path):
    if not SileroVad.available():
        pytest.skip("Silero VAD model/deps are not available")
    model = Path(__file__).resolve().parents[1] / "installer" / "payload" / "piper" / "voices" / "ru_RU-dmitri-medium.onnx"
    try:
        from piper_tts import PiperVoice
    except Exception:
        pytest.skip("piper-tts is not installed")
    if not model.is_file():
        pytest.skip("Piper voice is not available")
    wav_path = tmp_path / "speech.wav"
    voice = PiperVoice.load(str(model))
    with wave.open(str(wav_path), "wb") as wav_file:
        voice.synthesize_wav("Привет, это проверка голосовой активности.", wav_file)
    import numpy as np

    with wave.open(str(wav_path), "rb") as wav_file:
        sr = wav_file.getframerate()
        samples = np.frombuffer(wav_file.readframes(wav_file.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    indices = (np.arange(int(len(samples) * 16000 / sr)) * sr / 16000).astype(int)
    speech = (samples[indices] * 32768).astype(np.int16).tobytes()
    vad = SileroVad()
    probabilities = [vad.process(speech[i : i + 2000]) for i in range(0, len(speech), 2000)]
    assert max(probabilities) > 0.8
    silent = b"\x00\x00" * 16000
    assert vad.process(silent) < 0.2
