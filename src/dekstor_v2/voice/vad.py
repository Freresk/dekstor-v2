"""Optional Silero VAD (ONNX) used alongside the energy-based VAD."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)


def vad_model_path() -> Path | None:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        install_dir = Path(sys.executable).resolve().parent
        candidates.append(install_dir / "vad" / "silero_vad.onnx")
    candidates.append(
        Path(__file__).resolve().parents[3] / "installer" / "payload" / "vad" / "silero_vad.onnx"
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


class SileroVad:
    """Small streaming wrapper around silero_vad.onnx (v5 inputs).

    Audio must be mono int16, 16 kHz.  Speech probability is returned for a
    block; blocks are split into 512-sample windows with a 64-sample context.
    """

    def __init__(self, model_path: Path | None = None) -> None:
        import numpy as np
        import onnxruntime as ort

        path = model_path or vad_model_path()
        if path is None or not path.is_file():
            raise RuntimeError("Модель Silero VAD не найдена.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        self._session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        self._np = np
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, 64), dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)

    @staticmethod
    def available() -> bool:
        try:
            if vad_model_path() is None:
                return False
            import numpy  # noqa: F401
            import onnxruntime  # noqa: F401
            return True
        except Exception:
            return False

    def reset(self) -> None:
        np = self._np
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, 64), dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)

    def process(self, data: bytes) -> float:
        np = self._np
        if not data:
            return 0.0
        samples = np.frombuffer(data[: len(data) - (len(data) % 2)], dtype=np.int16).astype(np.float32) / 32768.0
        self._pending = np.concatenate([self._pending, samples])
        probabilities: list[float] = []
        while len(self._pending) >= 512:
            chunk = self._pending[:512].reshape(1, 512)
            self._pending = self._pending[512:]
            input_tensor = np.concatenate([self._context, chunk], axis=1)
            output, self._state = self._session.run(
                None,
                {
                    "input": input_tensor.astype(np.float32),
                    "state": self._state,
                    "sr": np.array(16000, dtype=np.int64),
                },
            )
            self._context = chunk[:, -64:]
            probabilities.append(float(output[0, 0]))
        return max(probabilities) if probabilities else 0.0
