"""GUI-thread audio playback for Edge-TTS / Silero files."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)


class AudioPlayer(QObject):
    finished = Signal()
    error = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._player = None
        self._output = None
        self._winsound = None
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._player = QMediaPlayer(self)
            self._output = QAudioOutput(self)
            self._player.setAudioOutput(self._output)
            self._player.mediaStatusChanged.connect(self._on_status)
            self._player.errorOccurred.connect(self._on_error)
        except Exception as exc:  # QtMultimedia is optional at runtime
            log.warning("QtMultimedia недоступен, останется winsound для WAV: %s", exc)

    def play(self, path: str) -> None:
        path = str(path)
        if self._player is not None:
            from PySide6.QtCore import QUrl

            self._player.setSource(QUrl.fromLocalFile(path))
            self._player.play()
            return
        if sys.platform == "win32" and path.lower().endswith(".wav"):
            try:
                import winsound

                self._winsound = winsound
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            except Exception as exc:
                self.error.emit(f"Не удалось воспроизвести звук: {exc}")
                return
        self.error.emit("Воспроизведение аудио недоступно: QtMultimedia не загрузился.")

    def stop(self) -> None:
        if self._player is not None:
            self._player.stop()
        elif self._winsound is not None:
            try:
                self._winsound.PlaySound(None, self._winsound.SND_PURGE)
            except Exception:
                pass

    def _on_status(self, status) -> None:
        try:
            from PySide6.QtMultimedia import QMediaPlayer

            if status == QMediaPlayer.MediaStatus.EndOfMedia:
                self.finished.emit()
                path = self._player.source().toLocalFile()
                if path and any(prefix in Path(path).name for prefix in ("dekstor-edge-", "dekstor-piper-")):
                    try:
                        Path(path).unlink(missing_ok=True)
                    except OSError:
                        pass
        except Exception:
            log.debug("Media status handling failed", exc_info=True)

    def _on_error(self, error, error_string: str = "") -> None:
        del error
        self.error.emit(error_string or "Ошибка воспроизведения аудио")
