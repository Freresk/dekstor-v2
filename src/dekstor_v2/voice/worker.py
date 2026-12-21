"""Background wake-word loop built on top of Vosk's streaming recognizer."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QThread, Signal

from ..nlp.normalizer import contains_wake_word, strip_wake_word
from .stt import STTService, STTUnavailable

log = logging.getLogger(__name__)


class WakeWordWorker(QThread):
    transcript = Signal(str)
    wake_detected = Signal()
    level = Signal(float)
    error = Signal(str)
    listening_changed = Signal(bool)

    def __init__(self, stt: STTService, wake_words: list[str], parent=None) -> None:
        super().__init__(parent)
        self.stt = stt
        # Keep recognition of common Vosk spellings even if the config was
        # created by an older Dekstor build.
        builtin_variants = (
            "декстор",
            "декстер",
            "декстера",
            "декстар",
            "декстыр",
            "декстир",
            "дек",
            "дек стор",
            "дэкстор",
            "дэкстер",
            "дэкстера",
            "дэкстар",
            "дэкстыр",
        )
        self.wake_words = list(dict.fromkeys([*wake_words, *builtin_variants]))
        self._running = threading.Event()
        self._paused = threading.Event()

    def stop(self) -> None:
        self._running.clear()
        self.stt.stop()
        self.wait(3000)

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def run(self) -> None:  # noqa: D401 - Qt thread entry point
        self._running.set()
        awaiting_command = False
        while self._running.is_set():
            if self._paused.is_set():
                self.msleep(100)
                continue
            self.listening_changed.emit(True)
            try:
                text = self.stt.listen_once(
                    max_seconds=8.0,
                    silence_seconds=0.55,
                    on_level=lambda value: self.level.emit(value),
                )
            except STTUnavailable as exc:
                self.error.emit(str(exc))
                break
            except Exception as exc:
                self.error.emit(f"Голосовой ввод остановлен: {exc}")
                break
            finally:
                self.listening_changed.emit(False)
            if not text:
                continue
            log.debug("Vosk final: %r", text)
            if awaiting_command:
                awaiting_command = False
                log.info("Wake command: %r", text)
                self.transcript.emit(text)
                continue
            if contains_wake_word(text, self.wake_words):
                command, present = strip_wake_word(text, self.wake_words)
                if present:
                    log.info("Wake word detected; command=%r", command)
                    self.wake_detected.emit()
                if command:
                    self.transcript.emit(command)
                else:
                    awaiting_command = True
            # Without a wake word, continuous mode stays idle; it must not
            # treat ambient conversation as commands.
        self.listening_changed.emit(False)
