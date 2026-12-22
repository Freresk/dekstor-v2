"""Text-to-speech engines with a uniform, non-blocking service."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from ..constants import cache_dir
from ..core.event_bus import EventBus

log = logging.getLogger(__name__)

SILERO_SPEAKERS = ["aidar", "baya", "kseniya", "eugene", "random"]
EDGE_VOICES = [
    "ru-RU-SvetlanaNeural",
    "ru-RU-DmitryNeural",
    "ru-RU-DariyaNeural",
    "en-US-JennyNeural",
    "en-US-GuyNeural",
]

_MALE_SAPI_MARKERS = ("pavel", "dmitry", "yuri", "yuriy", "male", "муж")
_FEMALE_SAPI_MARKERS = ("irina", "svetlana", "zira", "female", "жен")


_SPEECH_URL = re.compile(r"(?:https?|ftp|steam|file|mailto|magnet):[^\s<>\"']+", re.I)
_SPEECH_WIN_PATH = re.compile(r"(?<!\w)[A-Za-z]:[\\/][^\r\n]*")
_SPEECH_UNC_PATH = re.compile(r"\\\\[^\s]+")
_SPEECH_DOMAIN = re.compile(
    r"\b(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:/[^\s]*)?", re.I
)
_SPEECH_FILE = re.compile(
    r"\b[\w-]+\.(?:pdf|docx?|xlsx?|pptx?|txt|csv|md|json|log|png|jpe?g|webp|gif|bmp|"
    r"mp3|mp4|wav|zip|rar|7z|exe|lnk|py|js|ts|html|css)\b",
    re.I,
)


def safe_speech_text(text: str) -> str:
    """Remove URLs, Windows/UNC paths and filenames before speaking.

    Confirmations like «Открываю https://...» or «Проводник открыт. Папка:
    C:\\...» should sound short.  The chat still shows the full path/URL.
    """
    value = str(text or "").replace("\r", " ").replace("\n", " ")
    value = _SPEECH_URL.sub(" ", value)
    value = _SPEECH_WIN_PATH.sub(" ", value)
    value = _SPEECH_UNC_PATH.sub(" ", value)
    value = _SPEECH_DOMAIN.sub(" ", value)
    value = _SPEECH_FILE.sub(" ", value)
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"\s+([,.;:!?])", r"\1", value)
    # Labels left after removing the value: "Папка:", "Файл:", "Ссылка:".
    value = re.sub(r"^(?:Папка|Путь|Файл|Ссылка|URL)\s*:\s*", "", value, flags=re.I)
    value = re.sub(r"\s+(?:Папка|Путь|Файл|Ссылка|URL)\s*:?\s*$", "", value, flags=re.I)
    value = re.sub(r"[\s:;,—–-]+$", "", value)
    return value.strip()


def short_action_speech(
    text: str,
    *,
    success: bool = True,
    steps: list[str] | tuple[str, ...] | None = None,
    max_chars: int = 110,
) -> str:
    """Speak a result briefly — a chain of many actions must not be read out.

    The full message stays in chat/log.  Typical results:
      * 1 step, short message → unchanged safe text;
      * many steps / long text → «Готово. Действий: 8.»;
      * cancelled → «Отменено.»; other failures → «Не получилось.».
    """
    value = safe_speech_text(text)
    step_list = [str(item) for item in (steps or []) if str(item)]
    low = value.casefold()
    if not success:
        if any(marker in low for marker in ("отмен", "cancel", "останов")):
            return "Отменено."
        if any(marker in low for marker in ("запрещ", "нельзя", "политик", "нет доступа")):
            return "Действие запрещено."
        return "Не получилось."
    # Video switches: speak one short phrase, never the video title or the
    # repeated «YouTube - Google Chrome» window suffix from chat.
    step_low = [item.casefold() for item in step_list]
    if (
        any("youtube_next_video" in item or "youtube.next_video" in item for item in step_low)
        or low.startswith("следующее видео:")
    ):
        return "Следующее видео."
    if (
        any("youtube_video_by_index" in item or "youtube.video_by_index" in item for item in step_low)
        or re.match(
            r"^(?:второе|третье|четв[её]ртое|пятое|шестое|седьмое|восьмое|девятое|десятое|видео №\d+)\s+видео:",
            low,
        )
    ):
        return "Видео включено."
    if not value or len(step_list) >= 4:
        return f"Готово. Действий: {len(step_list)}." if len(step_list) >= 4 else "Готово."
    if len(value) > 140:
        return "Готово."
    if len(value) <= max_chars:
        return value
    first = re.split(r"(?<=[.!?…])\s+", value)[0].strip()
    if len(first) <= max_chars:
        return first.rstrip(" .") + "."
    cut = first[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:—–-")
    return (cut + ".") if cut else "Готово."


def _plain_speech_text(text: str) -> str:
    """Strip markdown/code so Edge-TTS does not receive huge/unsupported XML."""
    value = re.sub(r"```.*?```", " Код пропущен. ", text, flags=re.DOTALL)
    value = re.sub(r"`([^`]+)`", r"\1", value)
    value = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"https?://\S+", " ссылка ", value)
    value = re.sub(r"[*_>#|]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) > 1200:
        value = value[:1200].rsplit(" ", 1)[0] + "…"
    return value or text.strip()[:400]


class TTSService(QObject):
    """Queues speech on a dedicated thread so the Qt event loop stays free.

    File-based engines (Edge/Silero) emit :attr:`audio_ready`; the UI owns a
    ``QMediaPlayer`` and plays the file on the GUI thread. SAPI5 speaks
    directly on the worker thread.
    """

    audio_ready = Signal(str)
    stop_requested = Signal()
    state_changed = Signal(str)
    engine_used = Signal(str, str)

    def __init__(
        self,
        config_provider: Callable[[], Any],
        event_bus: EventBus | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.config_provider = config_provider
        self.event_bus = event_bus
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dekstor-tts")
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._speaking = False
        self._last_error = ""
        self._sapi_voice = None
        self._edge_fallback_notified = False
        self._edge_retry_at = 0.0
        self._piper_ready = False
        self._piper_voice = None
        self._piper_voice_path = ""

    @property
    def speaking(self) -> bool:
        return self._speaking

    @property
    def last_error(self) -> str:
        return self._last_error

    def _set_state(self, state: str) -> None:
        if self.event_bus is not None:
            self.event_bus.state_changed.emit(state)

    def _enabled(self) -> bool:
        try:
            return bool(self.config_provider().voice.tts_enabled)
        except Exception:
            return True

    def speak(
        self,
        text: str,
        voice: str | None = None,
        engine: str | None = None,
        force: bool = False,
    ) -> None:
        text = (text or "").strip()
        if not text or not self._enabled():
            return
        future = self._executor.submit(self._speak_blocking, text, voice, engine, force)
        future.add_done_callback(self._on_done)

    async def speak_async(
        self,
        text: str,
        voice: str | None = None,
        engine: str | None = None,
        force: bool = False,
    ) -> None:
        if not self._enabled():
            return
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._speak_blocking, text, voice, engine, force)

    def _on_done(self, future) -> None:
        try:
            future.result()
        except Exception as exc:  # already reported inside
            log.debug("TTS worker error: %s", exc)
        finally:
            self._speaking = False
            self._set_state("idle")

    def _speak_blocking(
        self,
        text: str,
        voice: str | None,
        engine_override: str | None = None,
        force: bool = False,
    ) -> None:
        config = self.config_provider()
        if not config.voice.tts_enabled:
            return
        with self._lock:
            self._speaking = True
            self._stop.clear()
        self._set_state("speaking")
        custom = config.voice.custom_phrases.get(text)
        if not custom:
            custom = next(
                (
                    path
                    for phrase, path in config.voice.custom_phrases.items()
                    if phrase.strip().casefold() == text.strip().casefold()
                ),
                None,
            )
        if custom:
            path = Path(os.path.expandvars(custom)).expanduser()
            if path.is_file():
                self.audio_ready.emit(str(path))
                return
        engine = engine_override or config.voice.tts_engine
        # If Microsoft's endpoint is rate-limiting us, do not pay the network
        # retry cost for every sentence. Use local SAPI5 for five minutes.
        if engine == "edge" and not force and time.monotonic() < self._edge_retry_at:
            engine = "sapi5"
        selected_voice = voice or config.voice.tts_voice
        safe_text = safe_speech_text(text)
        if not safe_text:
            return
        spoken_text = _plain_speech_text(safe_text)
        try:
            if engine == "sapi5":
                self.engine_used.emit("sapi5", selected_voice or "системный")
                self._speak_sapi5(spoken_text, selected_voice, config)
            elif engine == "edge":
                actual_voice = self._speak_edge(spoken_text, selected_voice, config)
                self._edge_retry_at = 0.0
                self.engine_used.emit("edge", actual_voice or selected_voice)
            elif engine == "silero":
                self.engine_used.emit("silero", selected_voice or "aidar")
                self._speak_silero(spoken_text, selected_voice, config)
            elif engine == "piper":
                actual_voice = self._speak_piper(spoken_text, selected_voice, config)
                self.engine_used.emit("piper", actual_voice or selected_voice)
            else:
                self._speak_sapi5(spoken_text, selected_voice, config)
        except Exception as exc:
            self._last_error = str(exc)
            log.warning("TTS %s failed: %s", engine, exc)
            if engine == "edge":
                self._edge_retry_at = time.monotonic() + 300
            # Never leave the user without a voice because an online voice
            # was rate-limited or a service stream broke. Fall back silently
            # to SAPI5; only report an error if the system voice also fails.
            if engine == "sapi5":
                if self.event_bus is not None:
                    self.event_bus.error.emit(f"Озвучка недоступна: {exc}")
                raise
            try:
                self.engine_used.emit("sapi5", "системный fallback")
                self._speak_sapi5(spoken_text, "", config)
                if self.event_bus is not None and not self._edge_fallback_notified:
                    self._edge_fallback_notified = True
                    self.event_bus.info.emit(
                        "Edge-TTS временно недоступен, использую системный голос SAPI5."
                    )
            except Exception as fallback_exc:
                self._last_error = f"{exc}; SAPI5: {fallback_exc}"
                if self.event_bus is not None:
                    self.event_bus.error.emit(
                        f"Озвучка недоступна: Edge-TTS и SAPI5 не сработали."
                    )
                raise RuntimeError(self._last_error) from fallback_exc

    # ------------------------------------------------------------------
    # SAPI5
    # ------------------------------------------------------------------
    def _sapi_voices(self) -> list[str]:
        if sys.platform != "win32":
            return []
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            return [str(voice.GetDescription()) for voice in speaker.GetVoices()]
        except Exception:
            return []

    def _speak_sapi5(self, text: str, voice: str, config) -> None:
        if sys.platform != "win32":
            raise RuntimeError("SAPI5 доступен только в Windows")
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            try:
                import pyttsx3
            except ImportError as exc:
                raise RuntimeError("SAPI5 недоступен: установите pywin32 или pyttsx3.") from exc
            engine = pyttsx3.init()
            engine.setProperty("rate", max(50, 180 + int(config.voice.tts_rate) * 10))
            engine.setProperty("volume", float(config.voice.tts_volume))
            engine.say(text)
            engine.runAndWait()
            return
        pythoncom.CoInitialize()
        speaker = win32com.client.Dispatch("SAPI.SpVoice")
        speaker.Rate = max(-10, min(10, int(config.voice.tts_rate)))
        speaker.Volume = max(0, min(100, int(float(config.voice.tts_volume) * 100)))
        try:
            tokens = list(speaker.GetVoices())
            selected = None
            if voice and voice not in {"random", "default"}:
                for token in tokens:
                    if voice.casefold() in str(token.GetDescription()).casefold():
                        selected = token
                        break
            if selected is None:
                gender = getattr(config.voice, "tts_gender", "female")
                markers = _MALE_SAPI_MARKERS if gender == "male" else _FEMALE_SAPI_MARKERS
                for token in tokens:
                    description = str(token.GetDescription()).casefold()
                    if any(marker in description for marker in markers):
                        selected = token
                        break
            if selected is None and tokens and voice not in {"random", "default"}:
                selected = tokens[0]
            if selected is not None:
                speaker.Voice = selected
        except Exception:
            log.debug("SAPI voice selection failed", exc_info=True)
        speaker.Speak(text, 0)  # synchronous; worker thread is dedicated

    # ------------------------------------------------------------------
    # Edge-TTS
    # ------------------------------------------------------------------
    def _speak_edge(self, text: str, voice: str, config) -> str:
        try:
            import edge_tts
        except ImportError as exc:
            raise RuntimeError("Edge-TTS не установлен: pip install edge-tts") from exc
        default_voice = (
            "ru-RU-DmitryNeural"
            if getattr(config.voice, "tts_gender", "female") == "male"
            else "ru-RU-SvetlanaNeural"
        )
        voice = voice or default_voice
        if voice not in EDGE_VOICES:
            voice = default_voice
        out_dir = Path(cache_dir())
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"dekstor-edge-{int(time.time() * 1000)}.mp3"
        rate = f"{int(config.voice.tts_rate) * 5:+d}%"
        volume = f"{int((float(config.voice.tts_volume) - 1.0) * 100):+d}%"
        pitch = f"{int(config.voice.tts_pitch) * 5:+d}Hz"

        # Microsoft occasionally closes a specific voice stream (Dmitry is
        # particularly flaky). Try Russian voices in order before giving up.
        candidates = [voice] + [
            item
            for item in EDGE_VOICES
            if item.startswith("ru-") and item != voice
        ]
        last_error: Exception | None = None
        for candidate in candidates:
            async def synthesize(selected: str = candidate, target: Path = out) -> None:
                communicate = edge_tts.Communicate(
                    text, selected, rate=rate, volume=volume, pitch=pitch
                )
                await communicate.save(str(target))

            try:
                asyncio.run(synthesize())
            except Exception as exc:
                last_error = exc
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            if candidate != voice:
                log.warning("Edge voice %s failed; used fallback voice %s", voice, candidate)
            self.audio_ready.emit(str(out))
            return candidate
        raise RuntimeError(f"Edge-TTS: {last_error}") from last_error

    # ------------------------------------------------------------------
    # Piper (local, optional external binary + ONNX voice)
    # ------------------------------------------------------------------
    def _piper_root(self) -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent / "piper"
        return Path(__file__).resolve().parents[3] / "installer" / "payload" / "piper"

    def _piper_models(self, config) -> list[Path]:
        models: list[Path] = []
        root_models = self._piper_root() / "voices"
        if root_models.is_dir():
            models.extend(sorted(root_models.glob("*.onnx")))
        configured = str(getattr(config.voice, "piper_model", "") or "").strip()
        if configured:
            path = Path(configured).expanduser()
            if path.is_file() and path.suffix.casefold() == ".onnx" and path not in models:
                models.insert(0, path)
        return models

    def _piper_paths(self, config, voice: str) -> tuple[Path, Path]:
        root = self._piper_root()
        exe = Path(str(getattr(config.voice, "piper_exe", "") or "").strip()).expanduser()
        if not exe.is_file():
            exe = root / "piper.exe"
        models = self._piper_models(config)
        if not models:
            raise RuntimeError(
                "Piper не установлен: нет piper.exe или голосовой модели .onnx. "
                "Скачайте Piper и русский голос в Настройки → Голос → Piper."
            )
        chosen = models[0]
        wanted = (voice or "").strip()
        if wanted and wanted not in {"default", "random"}:
            for model in models:
                if model.stem.casefold() == wanted.casefold() or model.stem.casefold() == Path(wanted).stem.casefold():
                    chosen = model
                    break
        return exe, chosen

    def _piper_config(self, model: Path) -> Path:
        """Old Piper builds reject multi-codepoint IPA keys in new voices.

        Remove those unused keys and cache a sanitized config next to the app
        cache; the original voice files stay untouched.
        """
        src = Path(str(model) + ".json")
        target = Path(cache_dir()) / f"piper-{model.stem}-config.json"
        if not src.is_file():
            if target.is_file():
                return target
            raise RuntimeError(f"Не найден конфиг голоса Piper: {src}")
        data = json.loads(src.read_text(encoding="utf-8"))
        phonemes = data.get("phoneme_id_map")
        if isinstance(phonemes, dict):
            for key in [k for k in phonemes if len(k) != 1]:
                phonemes.pop(key, None)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return target

    def _speak_piper(self, text: str, voice: str, config) -> str:
        exe, model = self._piper_paths(config, voice)
        if not exe.is_file():
            raise RuntimeError(
                "Piper не установлен. Скачайте piper.exe и голос .onnx в Настройки → Голос → Piper."
            )
        out = Path(cache_dir()) / f"dekstor-piper-{int(time.time() * 1000)}.wav"
        out.parent.mkdir(parents=True, exist_ok=True)
        length_scale = max(0.65, min(1.8, 1.0 - float(config.voice.tts_rate) * 0.06))

        # On Python 3.13+ the piper-tts package is available and handles new
        # voices (e.g. ru_RU-dmitri-medium).  Prefer it; the bundled old
        # piper.exe below remains a fallback for builds without the package.
        try:
            import wave

            from piper_tts import PiperVoice, SynthesisConfig
        except Exception:
            PiperVoice = None
        if PiperVoice is not None:
            try:
                voice_key = str(model.resolve())
                if self._piper_voice is None or self._piper_voice_path != voice_key:
                    self._piper_voice = PiperVoice.load(voice_key)
                    self._piper_voice_path = voice_key
                with wave.open(str(out), "wb") as wav_file:
                    self._piper_voice.synthesize_wav(
                        text,
                        wav_file,
                        SynthesisConfig(length_scale=length_scale),
                    )
                if not out.is_file() or out.stat().st_size < 100:
                    raise RuntimeError("Piper создал пустой WAV.")
                self._scale_wav(out, float(config.voice.tts_volume))
                self.audio_ready.emit(str(out))
                return model.stem
            except Exception as exc:
                log.warning("Piper Python engine failed, trying bundled binary: %s", exc)
                self._piper_voice = None
                self._piper_voice_path = ""
        config_path = self._piper_config(model)
        command = [
            str(exe),
            "--model", str(model),
            "--config", str(config_path),
            "--output_file", str(out),
            "--length_scale", f"{length_scale:.2f}",
            "--sentence_silence", "0.2",
            "--quiet",
        ]
        espeak_data = exe.parent / "espeak-ng-data"
        if espeak_data.is_dir():
            command.extend(["--espeak_data", str(espeak_data)])
        try:
            result = subprocess.run(
                command,
                input=text,
                text=True,
                encoding="utf-8",
                capture_output=True,
                timeout=120,
                cwd=str(exe.parent),
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )
        except Exception as exc:
            raise RuntimeError(f"Piper: {exc}") from exc
        if result.returncode != 0 or not out.is_file():
            try:
                out.unlink(missing_ok=True)
            except OSError:
                pass
            detail = (result.stderr or result.stdout or "").strip()[:240]
            raise RuntimeError(f"Piper не синтезировал голос (код {result.returncode}): {detail}")
        try:
            self._scale_wav(out, float(config.voice.tts_volume))
        except Exception:
            log.debug("Piper WAV volume scaling failed", exc_info=True)
        self.audio_ready.emit(str(out))
        return model.stem

    @staticmethod
    def _scale_wav(path: Path, volume: float) -> None:
        volume = max(0.0, min(1.0, volume))
        if volume >= 0.999:
            return
        import array
        import wave

        with wave.open(str(path), "rb") as source:
            params = source.getparams()
            frames = source.readframes(source.getnframes())
        samples = array.array("h")
        samples.frombytes(frames)
        for index, sample in enumerate(samples):
            samples[index] = int(sample * volume)
        with wave.open(str(path), "wb") as target:
            target.setparams(params)
            target.writeframes(samples.tobytes())

    # ------------------------------------------------------------------
    # Silero
    # ------------------------------------------------------------------
    def _speak_silero(self, text: str, voice: str, config) -> None:
        try:
            import torch
        except ImportError as exc:
            raise RuntimeError(
                "Silero TTS требует torch и torchaudio. Установите их по инструкции в README."
            ) from exc
        speaker = voice if voice in SILERO_SPEAKERS else "aidar"
        if speaker == "random":
            speaker = "aidar"
        try:
            model, _ = torch.hub.load(
                repo_or_dir="snakers4/silero-models",
                model="silero_tts",
                language="ru",
                speaker="v3_1_ru",
                trust_repo=True,
            )
            model.to(torch.device("cpu"))
            audio = model.apply_tts(
                text=text,
                speaker=speaker,
                sample_rate=48000,
                put_accent=True,
                put_yo=True,
            )
            import torchaudio

            out = Path(cache_dir()) / f"dekstor-silero-{int(time.time() * 1000)}.wav"
            out.parent.mkdir(parents=True, exist_ok=True)
            torchaudio.save(str(out), audio.unsqueeze(0), 48000)
            self.audio_ready.emit(str(out))
        except Exception as exc:
            raise RuntimeError(f"Silero TTS: {exc}") from exc

    # ------------------------------------------------------------------
    # Catalog / control
    # ------------------------------------------------------------------
    def voices(self, engine: str | None = None) -> list[str]:
        selected = engine or self.config_provider().voice.tts_engine
        if selected == "sapi5":
            return self._sapi_voices() or ["Системный голос Windows"]
        if selected == "edge":
            return EDGE_VOICES
        if selected == "silero":
            return SILERO_SPEAKERS
        if selected == "piper":
            try:
                return [model.stem for model in self._piper_models(self.config_provider())]
            except Exception:
                return []
        return []

    def stop(self) -> None:
        self._stop.set()
        self.stop_requested.emit()
        try:
            if sys.platform == "win32":
                import pythoncom
                import win32com.client

                pythoncom.CoInitialize()
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                speaker.Speak("", 2)  # purge async queue
        except Exception:
            log.debug("SAPI purge failed", exc_info=True)
        self._speaking = False
        self._set_state("idle")

    def shutdown(self) -> None:
        self.stop()
        self._executor.shutdown(wait=False, cancel_futures=True)
