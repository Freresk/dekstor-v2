"""Offline Russian speech recognition through Vosk."""

from __future__ import annotations

import array
import asyncio
import ctypes
import json
import logging
import math
import queue
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..constants import voice_models_dir
from ..nlp.normalizer import normalize

log = logging.getLogger(__name__)

MODEL_PAGE = "https://alphacephei.com/vosk/models"
MODEL_FILENAME = "vosk-model-ru-0.42"
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-ru-0.42.zip"


class STTUnavailable(RuntimeError):
    pass


@dataclass(slots=True)
class STTStatus:
    available: bool
    model_path: str
    message: str


def _apply_agc(data: bytes, level: float, target: float = 0.04, max_gain: float = 3.0) -> bytes:
    """Gently lift quiet speech before Vosk; never amplify near-silence/noise."""
    if not data or level < 0.0022 or level >= target:
        return data
    gain = min(max_gain, max(1.0, target / max(level, 0.0001)))
    if gain <= 1.02:
        return data
    try:
        samples = array.array("h")
        samples.frombytes(data[: len(data) - (len(data) % 2)])
        for index, sample in enumerate(samples):
            value = int(sample * gain)
            samples[index] = 32767 if value > 32767 else (-32768 if value < -32768 else value)
        return samples.tobytes()
    except Exception:
        return data


def _rms(data: bytes) -> float:
    if not data:
        return 0.0
    samples = array.array("h")
    try:
        samples.frombytes(data[: len(data) - (len(data) % 2)])
    except Exception:
        return 0.0
    if not samples:
        return 0.0
    total = sum(sample * sample for sample in samples)
    return min(1.0, math.sqrt(total / len(samples)) / 32768.0)


class STTService:
    def __init__(self, config_provider: Callable[[], Any]) -> None:
        self.config_provider = config_provider
        self._model = None
        self._model_path: Path | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._vosk = None
        self._sounddevice = None
        self._noise_floor = 0.0
        self._silero_vad = None
        self._silero_checked = False

    # ------------------------------------------------------------------
    # Availability.
    # ------------------------------------------------------------------
    def _imports(self):
        try:
            import sounddevice
            import vosk
        except ImportError as exc:
            raise STTUnavailable(
                "Распознавание речи недоступно: установите vosk и sounddevice. "
                "На Python 3.14+ используйте Python 3.11–3.13 для голосового стека."
            ) from exc
        vosk.SetLogLevel(-1)
        self._vosk = vosk
        self._sounddevice = sounddevice
        return vosk, sounddevice

    def model_path(self) -> Path | None:
        configured = self.config_provider().voice.stt_model_path.strip()
        candidates: list[Path] = []
        if configured:
            candidates.append(Path(configured).expanduser())
        # The installer puts the bundled model next to the executable. This
        # also works on machines where %APPDATA% is locked down or has a
        # non-ASCII user name.
        if getattr(sys, "frozen", False):
            install_dir = Path(sys.executable).resolve().parent
            candidates.extend(
                [
                    install_dir / "vosk-model-small-ru-0.22",
                    install_dir / "models" / "vosk-model-small-ru-0.22",
                ]
            )
        base = voice_models_dir()
        candidates.extend(
            [
                base / "vosk-model-small-ru-0.22",
                base / MODEL_FILENAME,
                base / "vosk-model-ru-0.22",
            ]
        )
        for candidate in candidates:
            if self._valid_model_dir(candidate):
                return candidate
        return None

    @staticmethod
    def _valid_model_dir(candidate: Path) -> bool:
        return (
            candidate.is_dir()
            and (candidate / "conf").is_dir()
            and (candidate / "am" / "final.mdl").is_file()
            and (candidate / "graph").is_dir()
        )

    @staticmethod
    def _short_path(path: Path) -> str:
        """Return an ASCII 8.3 path for Vosk's C++ layer on Windows."""
        if sys.platform != "win32":
            return str(path)
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
            if length:
                return buffer.value
        except Exception:
            pass
        return str(path)

    def status(self) -> STTStatus:
        path = self.model_path()
        try:
            self._imports()
        except STTUnavailable as exc:
            return STTStatus(False, str(path or ""), str(exc))
        if path is None:
            return STTStatus(
                False,
                "",
                f"Русская модель Vosk не найдена. Переустановите Dekstor или укажите модель "
                f"в настройках. Ожидаемые папки: {voice_models_dir()} и папка установки.",
            )
        return STTStatus(True, str(path), "Vosk готов к работе (модель загрузится при первом запросе).")

    @property
    def available(self) -> bool:
        return self.status().available

    def _load_model(self):
        if self._model is not None:
            return self._model
        vosk, _ = self._imports()
        path = self.model_path()
        if path is None:
            raise STTUnavailable(
                f"Модель Vosk не найдена. Скачайте {MODEL_FILENAME} с {MODEL_PAGE} "
                f"и распакуйте в {voice_models_dir()}."
            )
        required = (path / "am" / "final.mdl", path / "conf", path / "graph")
        missing = [str(item) for item in required if not item.exists()]
        if missing:
            raise STTUnavailable(
                f"Модель Vosk повреждена или распакована не полностью: {path}. "
                f"Не найдено: {', '.join(missing)}. Переустановите Dekstor."
            )
        with self._lock:
            if self._model is None:
                model_arg = self._short_path(path)
                log.info("Загрузка модели Vosk: %s (Vosk path: %s)", path, model_arg)
                try:
                    self._model = vosk.Model(model_arg)
                except Exception as exc:
                    raise STTUnavailable(
                        f"Не удалось загрузить модель Vosk из {path}: {exc}. "
                        "Переустановите Dekstor или укажите рабочую модель в настройках."
                    ) from exc
                self._model_path = path
        return self._model

    # ------------------------------------------------------------------
    # Devices.
    # ------------------------------------------------------------------
    def input_devices(self) -> list[dict[str, Any]]:
        try:
            _, sounddevice = self._imports()
            devices = sounddevice.query_devices()
            rows: list[dict[str, Any]] = []
            for index, device in enumerate(devices):
                if int(device.get("max_input_channels", 0)) <= 0:
                    continue
                rows.append(
                    {
                        "index": index,
                        "name": str(device.get("name", f"Устройство {index}")),
                        "channels": int(device.get("max_input_channels", 1)),
                        "hostapi": int(device.get("hostapi", 0)),
                    }
                )
            return rows
        except Exception as exc:
            log.debug("Input device enumeration failed: %s", exc)
            return []

    def measure_noise(self, seconds: float = 1.5) -> float:
        """Measure ambient RMS so the user can calibrate sensitivity."""
        _, sounddevice = self._imports()
        import statistics

        levels: list[float] = []
        try:
            with sounddevice.RawInputStream(
                samplerate=16000,
                blocksize=2000,
                device=self._device_index(sounddevice),
                dtype="int16",
                channels=1,
            ) as stream:
                for _ in range(max(1, int(seconds * 8))):
                    data, _ = stream.read(2000)
                    levels.append(_rms(bytes(data)))
        except Exception as exc:
            raise STTUnavailable(f"Не удалось измерить шум микрофона: {exc}") from exc
        noise = statistics.median(levels) if levels else 0.0
        self._noise_floor = max(0.0, min(0.1, noise))
        return self._noise_floor

    def _device_index(self, sounddevice) -> int | None:
        configured = self.config_provider().voice.input_device.strip()
        if not configured:
            return None
        if configured.isdigit():
            return int(configured)
        for index, device in enumerate(sounddevice.query_devices()):
            if int(device.get("max_input_channels", 0)) > 0 and configured.casefold() in str(
                device.get("name", "")
            ).casefold():
                return index
        return None

    # ------------------------------------------------------------------
    # Recognition.
    # ------------------------------------------------------------------
    def listen_once(
        self,
        *,
        max_seconds: float = 12.0,
        silence_seconds: float = 1.0,
        on_level: Callable[[float], None] | None = None,
    ) -> str:
        """Blocking capture until silence or timeout. Returns recognised text."""
        vosk, sounddevice = self._imports()
        model = self._load_model()
        audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=64)
        device = self._device_index(sounddevice)

        def callback(indata, frames, time_info, status) -> None:
            del frames, time_info
            if status:
                log.debug("Audio status: %s", status)
            data = bytes(indata)
            try:
                audio_queue.put_nowait(data)
            except queue.Full:
                try:
                    audio_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    audio_queue.put_nowait(data)
                except queue.Full:
                    pass
            if on_level is not None:
                on_level(_rms(data))

        self._stop.clear()
        recognizer = vosk.KaldiRecognizer(model, 16000)
        started = time.monotonic()
        last_voice = started
        heard_voice = False
        result_text = ""
        try:
            voice_config = self.config_provider().voice
            sensitivity = float(voice_config.input_sensitivity)
            auto_gain = bool(getattr(voice_config, "auto_gain", True))
        except Exception:
            sensitivity = 0.55
            auto_gain = True
        base_threshold = max(0.003, 0.018 * (1.0 - max(0.0, min(1.0, sensitivity))) + 0.002)
        voice_threshold = max(base_threshold, self._noise_floor * 2.5)
        silero = self._get_silero_vad()
        if silero is not None:
            try:
                silero.reset()
            except Exception:
                silero = None
        try:
            with sounddevice.RawInputStream(
                samplerate=16000,
                blocksize=2000,
                device=device,
                dtype="int16",
                channels=1,
                callback=callback,
            ):
                while not self._stop.is_set():
                    try:
                        data = audio_queue.get(timeout=0.25)
                    except queue.Empty:
                        data = b""
                    if data:
                        level = _rms(data)
                        vad_speech = False
                        if silero is not None:
                            try:
                                vad_speech = silero.process(data) >= 0.5
                            except Exception:
                                log.debug("Silero VAD error, switching to energy VAD", exc_info=True)
                                silero = None
                        if level > voice_threshold or vad_speech:
                            heard_voice = True
                            last_voice = time.monotonic()
                        else:
                            # Slowly follow ambient noise while nobody speaks;
                            # this keeps hands-free listening usable in a noisy room.
                            self._noise_floor = max(
                                0.0,
                                min(0.1, 0.98 * self._noise_floor + 0.02 * level),
                            )
                            voice_threshold = max(base_threshold, self._noise_floor * 2.5)
                        recognized_data = _apply_agc(data, level) if auto_gain else data
                        if recognizer.AcceptWaveform(recognized_data):
                            payload = json.loads(recognizer.Result() or "{}")
                            text = normalize(str(payload.get("text", "")))
                            if text:
                                result_text = (result_text + " " + text).strip() if result_text else text
                                heard_voice = True
                                last_voice = time.monotonic()
                        else:
                            # Vosk's partial result is a more reliable sign of
                            # speech than raw RMS on quiet microphones.
                            try:
                                partial = json.loads(recognizer.PartialResult() or "{}").get("partial", "")
                            except Exception:
                                partial = ""
                            if partial:
                                heard_voice = True
                                last_voice = time.monotonic()
                    now = time.monotonic()
                    if now - started >= max_seconds:
                        break
                    if heard_voice and now - last_voice >= silence_seconds:
                        break
        except STTUnavailable:
            raise
        except Exception as exc:
            raise STTUnavailable(f"Ошибка микрофона: {exc}") from exc
        try:
            payload = json.loads(recognizer.FinalResult() or "{}")
            tail = normalize(str(payload.get("text", "")))
            if tail:
                result_text = (result_text + " " + tail).strip() if result_text else tail
        except Exception:
            pass
        return result_text.strip()

    def _get_silero_vad(self):
        if not self._silero_checked:
            self._silero_checked = True
            try:
                from .vad import SileroVad

                if SileroVad.available():
                    self._silero_vad = SileroVad()
                    log.info("Silero VAD подключён (ONNX).")
            except Exception as exc:
                log.debug("Silero VAD недоступен: %s", exc)
        return self._silero_vad

    async def listen_once_async(self, **kwargs: Any) -> str:
        return await asyncio.to_thread(self.listen_once, **kwargs)

    def stop(self) -> None:
        self._stop.set()

    def open_model_page(self) -> None:
        import webbrowser

        webbrowser.open(MODEL_PAGE, new=2)
